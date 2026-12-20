"""What the optics find under the current values, and the light paths the description states.

Nothing here decides what a microscope is made of. Which cubes are on the way, what is in place in
them and what they are set to all come from the instrument; what they do, from what optismall
predicted of it (`newswitch.instrument.predictions`): nothing here traces.
"""

from __future__ import annotations

import hashlib
import json
import math
import threading
from collections.abc import Callable, Mapping
from dataclasses import asdict
from typing import Any

import numpy as np

from newswitch.instrument import spec
from newswitch.instrument.deviation import MovedBy, off_design
from newswitch.instrument.naming import apart
from newswitch.instrument.options import StepperConfig
from newswitch.instrument.predict import Answer, Channel, Configuration, Landing, Sheet
from newswitch.instrument.predictions import Predictions
from newswitch.instrument.roles import Roles
from newswitch.instrument.spec import Instrument
from newswitch.managers.protocols.calibration import CalibrationManager
from newswitch.managers.services.element_facts import facts_of, spectrum_color
from newswitch.models.light_path import (
    CalibratedLightPath,
    LightEdge,
    LightElement,
    LightPath,
    LightPathSnapshot,
)
from newswitch.models.optics import ChannelSwap, DetectorOptics, OpticalChannel, SourceOptics
from newswitch.states.detector import DetectorState
from newswitch.states.optics import OpticsState


def _digest(payload: Mapping[str, Any]) -> str:
    """A stable hash of `payload`, whatever the order of its keys."""
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str).encode()
    return hashlib.blake2b(encoded, digest_size=16).hexdigest()


def _reading(variable: spec.Variable, value: Any) -> str:  # noqa: ANN401 - a variable's value
    """A variable's value, as it should read."""
    if variable.verb == "swaps":
        element = variable.slots[value]
        return getattr(element, "name", None) or f"slot {value}"
    return f"{value:g} {variable.unit}".strip()


class OpticsManager:
    """Publishes what the optics find, and says where a detector's pixels are."""

    def __init__(
        self,
        state: OpticsState,
        detector_state: DetectorState,
        calibration: CalibrationManager | None = None,
        instrument: Instrument | None = None,
        values: Callable[[], Mapping[str, Any]] | None = None,
        roles: Roles | None = None,
        predictions: Predictions | None = None,
    ) -> None:
        """A manager of `instrument`'s optics, whose current values `values` gives, as
        `predictions` say they do; a detector's pixels are where `calibration` measured them,
        where it did."""
        self.state = state
        self.detector_state = detector_state
        self.calibration = calibration
        self.instrument = instrument
        self.values = values or dict
        if instrument is not None and predictions is None:
            raise ValueError(f"{instrument.name}: an optics manager answers from predictions")
        self.predictions = predictions
        self.table = (
            None if instrument is None or predictions is None else predictions.table(instrument)
        )
        self.roles = roles
        self._in_focus: dict[str, tuple[float, float]] = {}
        """By move: where it last had something in focus, and where that was predicted to be."""
        self._published: dict[str, str] = {}
        self._refreshing = threading.Lock()

    def _path(self, name: str, values: Mapping[str, Any]) -> LightPath:
        """Every way light takes to the detector `name` under `values`, as the edges say: none,
        where the switches send it elsewhere."""
        assert self.instrument is not None
        seen = self.instrument.sample_of(name, values) is not None
        edges = self.instrument.edges_to(name, values) if seen else []
        cubes = dict.fromkeys(cube for edge in edges for cube in (edge.source, edge.target))
        return LightPath(
            detector=name,
            elements=[self._element(cube, values) for cube in cubes or [name]],
            edges=[LightEdge(e.source, e.target, e.via, e.side) for e in edges],
        )

    def _element(self, name: str, values: Mapping[str, Any]) -> LightElement:
        assert self.instrument is not None
        cube = self.instrument.cubes[name]
        element = cube.element_at(values)
        return LightElement(
            name=name,
            kind=element.kind,
            label=getattr(element, "name", None) or name,
            facts=facts_of(element),
            values={
                variable.name: _reading(variable, values[variable.name])
                for variable in cube.variables.values()
            },
        )

    def get_light_path_for_detector(self, detector: str) -> LightPath:
        """The light path of `detector`, as things are now."""
        return self._path(detector, self.values())

    def snapshot(
        self, path: LightPath, values: Mapping[str, Any] | None = None
    ) -> LightPathSnapshot:
        """`path` under `values`, or as things are now, keyed by what a calibration depends on."""
        assert self.instrument is not None and self.predictions is not None
        at = self.values() if values is None else values
        key = _digest(
            {
                # Not its windows: cutting part of an image out does not change where a pixel looks.
                "detector": path.detector,
                **{
                    variable: self._to_step(variable, at[variable])
                    for variable in sorted(self.predictions.influences.get(path.detector, ()))
                },
            }
        )
        return LightPathSnapshot(
            key=key,
            hash=_digest(
                {
                    "key": key,
                    **{
                        variable.name: at[variable.name]
                        for variable in self.instrument.variables.values()
                        if variable.verb == "swaps" or variable.cube in self.instrument.sources()
                    },
                }
            ),
            elements=path.elements,
            edges=path.edges,
        )

    def _to_step(self, name: str, value: Any) -> Any:  # noqa: ANN401 - what the variable holds
        """A value as far as it can tell one calibration from another: to within its step.

        Whether a variable changes a pixel at all was found by moving it a step, so less than that
        is the same calibration; and a motor that reports 12.000001 has not moved.
        """
        assert self.instrument is not None
        variable = self.instrument.variables[name]
        return value if variable.verb == "swaps" else round(float(value) / variable.step)

    def predicted(
        self, detector: str, values: Mapping[str, Any] | None = None
    ) -> CalibratedLightPath:
        """What the optics predict for a detector, in the terms of a calibration of it."""
        assert self.table is not None
        answer = self.table.answer(detector, self.values() if values is None else values)
        (xx, xy), (yx, yy) = answer.pixel_to_stage
        return CalibratedLightPath(
            affine_matrix=[
                [xx, xy, 0.0, 0.0],
                [yx, yy, 0.0, 0.0],
                [0.0, 0.0, 1.0, 0.0],
                [0.0, 0.0, 0.0, 1.0],
            ]
        )

    def scale_under(
        self, detector: str, values: Mapping[str, Any]
    ) -> tuple[CalibratedLightPath, bool]:
        """Where `detector`'s pixels would be under `values`, and whether that was measured."""
        snapshot = self.snapshot(self._path(detector, values), values)
        found = None if self.calibration is None else self.calibration.light_path(snapshot.key)
        if found is not None:
            return found, True
        return self.predicted(detector, values), False

    def depth_of_field_um(self, detector: str) -> float:
        """How deep what `detector` sees sharply is, in the light that is on."""
        assert self.table is not None
        return self.table.depth_of_field_um(detector, self.values())

    def found_focus(self, detector: str, keep: bool = False) -> None:
        """What focuses `detector` is in focus where it is now: defocus counts from there; and after
        the next start, too, through the light path it is seen through now, if told to `keep` it."""
        assert self.roles is not None and self.table is not None and self.instrument is not None
        values = self.values()
        found = self.table.configuration(detector, values)
        moves = self.roles.focuses(detector, self.instrument.seen_sample(detector, values))
        at = {move.name: float(values[move.name]) for move in moves}
        self._in_focus |= {move: (where, found.focus.at_um) for move, where in at.items()}
        if keep and self.calibration is not None:
            self.calibration.set_focus(detector, found.light, found.slots, at)
        self.refresh()

    def _defocus(self, name: str, values: Mapping[str, Any]) -> float:
        """How far what focuses `name` is from where it is in focus."""
        if self.roles is None or self.table is None:
            return 0.0
        found = self.table.configuration(name, values)
        kept = (
            None
            if self.calibration is None
            else self.calibration.focus(name, found.light, found.slots)
        )
        return sum(
            float(values[move.name]) - self._focused_at(move, found, kept or {})
            for move in self.roles.focuses(name, self.instrument.seen_sample(name, values))
        )

    def _focused_at(
        self, move: spec.Move, found: Configuration, kept: Mapping[str, float]
    ) -> float:
        """Where `move` has a detector in focus through the light path `found`: where that was found
        since the start (by as much elsewhere as predicted, if through another light path), else
        where it was `kept` from before, else where the optics predict it, else where it starts."""
        if move.name in self._in_focus:
            where, predicted = self._in_focus[move.name]
            return where + found.focus.at_um - predicted
        if move.name in kept:
            return float(kept[move.name])
        return found.focus.at_um or float(move.initial)

    # ------------------------------------------------------------- against the design

    def _sideways(self, detector: str, values: Mapping[str, Any]) -> list[spec.Move | None]:
        """What moves what `detector` sees along x, and along y; None, where nothing or several do."""
        assert self.roles is not None and self.instrument is not None
        sample = self.instrument.seen_sample(detector, values)
        found = [self.roles.sideways(detector, way, sample) for way in "xy"]
        return [moves[0] if len(moves) == 1 else None for moves in found]

    def off_design(self, detector: str) -> list[str]:
        """How what was measured of `detector`'s light path differs from its design, in words
        (`newswitch.instrument.deviation`); nothing, where it does not, or was not measured."""
        return self._off_design(detector, self.values())

    def _off_design(self, detector: str, values: Mapping[str, Any]) -> list[str]:
        found, measured = self.scale_under(detector, values)
        if not measured or self.roles is None or self.instrument is None:
            return []
        actuators = self.instrument.hardware.actuators
        moved_by = []
        for way, move in zip("xy", self._sideways(detector, values), strict=True):
            actuator = None if move is None else actuators.get(move.actuator or "")
            options = None if actuator is None else actuator.options
            moved_by.append(
                MovedBy(
                    way if move is None else move.name,
                    options.steps_per_um if isinstance(options, StepperConfig) else None,
                )
            )
        designed = self.predicted(detector, values)
        return off_design(found.affine_matrix, designed.affine_matrix, *moved_by)

    def reference(self, detector: str) -> dict[str, float]:
        """Where its design has each move with the sample's reference point in the middle of what
        `detector` sees, and in focus; nothing, where the design does not say."""
        assert self.predictions is not None and self.roles is not None
        assert self.instrument is not None and self.table is not None
        stated = self.predictions.reference
        if not stated:
            return {}
        values = self.values()
        looks_at = self.roles.looks_at(detector, values)
        found = {
            move.name: float(values[move.name])
            + (stated[move.name] - centre) / self.roles.per_um(detector, move, values)
            for move, centre in zip(self._sideways(detector, values), looks_at)
            if move is not None and move.name in stated
        }
        focuses = self.roles.focuses(detector, self.instrument.seen_sample(detector, values))
        at_um = self.table.configuration(detector, values).focus.at_um
        return found | {move.name: at_um for move in focuses if len(focuses) == 1}

    def zero_moved(self, name: str, by_um: float) -> None:
        """Where the move `name` is, is `by_um` further than thought, so where it was in focus too."""
        if name in self._in_focus:
            where, predicted = self._in_focus[name]
            self._in_focus[name] = (where + by_um, predicted)
        self.refresh()

    def _detector(self, name: str, values: Mapping[str, Any]) -> DetectorOptics:
        assert self.table is not None and self.instrument is not None
        answer: Answer = self.table.answer(name, values)
        path = self._path(name, values)
        found, calibrated = self.scale_under(name, values)
        matrix = found.affine_matrix
        height, width = self.detector_state.get(name).plane()
        return DetectorOptics(
            name=name,
            sample=self.instrument.seen_sample(name, values),
            calibrated=calibrated,
            pixel_to_stage=[[matrix[0][0], matrix[0][1]], [matrix[1][0], matrix[1][1]]],
            pixel_um=float(np.hypot(matrix[0][0], matrix[1][0])),
            field_width_um=float(np.hypot(matrix[0][0], matrix[1][0])) * width,
            field_height_um=float(np.hypot(matrix[0][1], matrix[1][1])) * height,
            spot_px=answer.spot_px,
            expected_counts=answer.light,
            read_noise_counts=answer.read_noise_counts,
            band_nm=answer.band_nm,
            depth_of_field_um=self.table.depth_of_field_um(name, values),
            defocus_um=self._defocus(name, values),
            plane_um=0.0 if self.roles is None else self.roles.plane_um(name, values),
            path=path,
            off_design=self._off_design(name, values),
        )

    def _source(self, name: str, values: Mapping[str, Any]) -> SourceOptics:
        assert self.table is not None and self.instrument is not None
        lit = self.instrument.samples_lit_by(name)
        sides = [
            route[-1].side
            for sample in lit
            for route in self.instrument.routes(self.instrument.illumination, name, sample)
        ]
        side = sides[0] if sides else None
        # How it lands on a sample a detector sees, and in which band a channel of it arrives
        # there (the design's), preferring a detector it makes one at.
        seeing_it = [
            detector
            for detector in self.instrument.detectors()
            if self.instrument.sample_of(detector, values) in lit
        ]
        seeing = next(
            (d for d in seeing_it if name in self.table.lights(d, values)),
            seeing_it[0] if seeing_it else None,
        )
        path = None if seeing is None else self.table.lights(seeing, values).get(name)
        band = None if path is None else path.band_nm
        landing = Landing() if seeing is None else self._lands(name, seeing, values)
        found = {
            "name": name,
            "side": side,
            "band_nm": band,
            "band_color": None if band is None else spectrum_color(band),
        }
        sheet = landing.sheet
        if sheet is not None:
            return SourceOptics(
                shape="sheet",
                field_um=landing.field_um,
                thickness_um=2.0 * sheet.waist_um,
                reach_um=sheet.rayleigh_um,
                along=sheet.along,
                edge_share=None if seeing is None else self._edge_share(sheet, values, seeing),
                **found,
            )
        if landing.field_um is not None:
            return SourceOptics(shape="field", field_um=landing.field_um, **found)
        return SourceOptics(shape="spot", **found)

    def _lands(self, name: str, detector: str, values: Mapping[str, Any]) -> Landing:
        """What of the sample `detector` sees the light of `name` lands on: a field or a
        sheet, as predicted where it makes a channel; or else (a filter holds it back) as it
        lands where it makes one, or as the description says."""
        assert self.table is not None and self.instrument is not None
        path = self.table.lights(detector, values).get(name)
        if path is not None and path.signal is not None:
            return path.signal
        sample = self.instrument.seen_sample(detector, values)
        for one in self.table.configurations:
            if one.light == name and one.sample == sample and one.signal is not None:
                return one.signal
        routes = self.instrument.routes(self.instrument.illumination, name, sample)
        fields = [route[-1].field for route in routes if route[-1].field is not None]
        return Landing(field_um=fields[-1] * 1000.0) if fields else Landing()

    def _named(self, channel: Channel, values: Mapping[str, Any]) -> tuple[str, str]:
        """A channel's name and description, as predicted for its light path."""
        assert self.table is not None
        under = {**values, **channel.swaps}
        found = self.table.configuration(channel.detector, under, channel.source)
        return found.channel or channel.source, found.description

    def _slot_label(self, name: str, slot: int) -> str:
        """What a swap has in `slot`, as it reads: its name, an open filter as open, else its kind."""
        assert self.instrument is not None
        element = self.instrument.variables[name].slots[slot]
        label = getattr(element, "name", None)
        if label:
            return label
        if isinstance(element, spec.Filter) and element.curve is None:
            return "open"
        return element.kind

    def _edge_share(self, sheet: Sheet, values: Mapping[str, Any], detector: str) -> float:
        """How strong a sheet still is at the edge of what `detector`, which sees it, sees."""
        assert self.table is not None and self.instrument is not None
        width, height = self.table.answer(detector, values).field_of_view_um
        half = (width if sheet.along == "x" else height) / 2.0
        return 1.0 / math.sqrt(1.0 + (half / sheet.rayleigh_um) ** 2)

    def _publish(self, field: str, value: Any) -> None:  # noqa: ANN401 - any of the state's fields
        """Set a field of the state, if it changed: what clients hold stays what they hold.

        Compared as text: a published value is turned into another class, so never equals a new one.
        """
        text = json.dumps(value, sort_keys=True, default=asdict)
        if self._published.get(field) != text:
            self._published[field] = text
            setattr(self.state, field, value)

    def refresh(self) -> None:
        """Publish what the optics find under the current values, as far as that changed.

        One at a time, values read to published: two actions finishing together must not leave what
        the older one read behind.
        """
        if self.instrument is None or self.table is None:
            return
        with self._refreshing:
            values = self.values()
            self._publish(
                "detectors",
                {
                    detector.name: self._detector(detector.name, values)
                    for detector in self.detector_state.detectors
                    if detector.delivers_images()
                    and self.instrument.sample_of(detector.name, values) is not None
                },
            )
            self._publish(
                "sources", {name: self._source(name, values) for name in self.instrument.sources()}
            )
            self._publish(
                "elements",
                {
                    name: self._element(name, values)
                    for detector in self.instrument.detectors()
                    if self.instrument.sample_of(detector, values) is not None
                    for edge in self.instrument.edges_to(detector, values)
                    for name in (edge.source, edge.target)
                },
            )
            channels = self.table.channels(values)
            named = apart(
                [self._named(c, values) for c in channels],
                channels,
                self._slot_label,
            )
            self._publish(
                "channels",
                [
                    OpticalChannel(
                        source=c.source,
                        detector=c.detector,
                        electrons=c.electrons,
                        name=name,
                        description=description,
                        sample=c.sample,
                        band_nm=c.band_nm,
                        swaps=[
                            ChannelSwap(name, slot, self._slot_label(name, slot))
                            for name, slot in c.swaps.items()
                        ],
                        field_width_um=c.field_um[0],
                        field_height_um=c.field_um[1],
                        depth_of_field_um=self.table.depth_of_field_um(
                            c.detector, {**values, **c.swaps}, c.source
                        ),
                    )
                    for c, (name, description) in zip(channels, named)
                ],
            )
