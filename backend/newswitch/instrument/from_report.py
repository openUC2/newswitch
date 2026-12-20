"""A microscope optikit designed, as newswitch runs it: its setup (`newswitch.instrument.setup`) as an
`Instrument`, and what its optics do as `Predictions`.

Everything that runs a microscope takes those two, whatever they were read from. A description
(``microscope.yml``) states the one and is traced for the other; a report has both, as optikit
traced its design when it exported it.

**Names.** A device and a part become a cube, named as the report names them, with ``_`` for what no
identifier has (``led-488`` is ``led_488``). The stage becomes ``stage``, whatever the report calls
it: it is the cube that holds the sample, and views look for it under that name.

**Light paths.** A sequence of the report goes from a light to the sample, or through it to a camera.
What lies behind the sample is how light gets from there to that camera, whichever light made it: the
report has no sequence for what a dye emits, so the way it takes is that one.

**Pixels.** The report's Jacobian J says how many pixels what is seen moves per micrometre of each
axis. What is seen moves against the stage, so a pixel is ``-J^-1`` micrometres on it, which is what
`newswitch.calibration.affine.calibrate_pixel_to_stage` measures.

**Where the stage is.** The report counts each axis from the design's zero, somewhere in the middle
of its travel; a motor counts from where it was homed. Until `calibrate_axes` measures how far that
is, the end of the travel the axis homes to is taken to be there (`_Build._counts_from`).

What the report does not say stays open, and no number is made up for it: how much light arrives
(`Configuration.signal`), how a camera counts it, how wide a light lands. Where something has to be
assumed, it says so here: an objective looks through air, and a dye emits within `EMITS_WITHIN_NM`
above what excites it.
"""

from __future__ import annotations

import math
import re
from collections import Counter, defaultdict
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass
from functools import cached_property
from typing import Any

import numpy as np

from newswitch.instrument.errors import SpecError
from newswitch.instrument.options import STEPPER_ID_TO_AXIS
from newswitch.instrument.predict import Configuration, Focus
from newswitch.instrument.predictions import Change, Predictions
from newswitch.instrument.report import (
    CameraConnection,
    CanopenConnection,
    Coordinates,
    DirectConnection,
    LightPath,
    LightSource,
    Optic,
    Quantity,
    Response,
    Step,
)
from newswitch.instrument.setup import SETUP_FILE, Setup
from newswitch.instrument.spec import SPEC, Instrument, instrument_of

#: The cube that holds the sample, with the stage's axes as its moves.
STAGE = "stage"
#: Which way of the image, or along the optical axis, each direction of a stage goes.
ALONG = {"x": "x", "y": "y", "z": "axis"}
#: An axis does what is at least this share of what the axis that does most of it does: below that
#: is what a trace's noise and the lean of an axis add.
COUNTS_FROM = 0.01
#: How far above what excites it a dye's light is looked for (nm).
EMITS_WITHIN_NM = 100

#: Light leaving a cube some way: the cube, and whether it is reflected or let through there.
_Hop = tuple[str, str | None]


def _identifier(name: str) -> str:
    found = re.sub(r"[^A-Za-z0-9_]", "_", name)
    return f"_{found}" if found[:1].isdigit() else found


def _of(value: float, unit: str) -> str:
    """A quantity as a description states it."""
    return f"{float(value)!r} {unit}"


@dataclass(frozen=True)
class _Way:
    """The steps of a sequence on one side of the sample, a step per part: how light leaves it."""

    steps: tuple[Step, ...]

    def parts(self) -> list[tuple[str, bool]]:
        """Each part, and whether it reflects the light."""
        found: dict[str, bool] = {}
        for step in self.steps:
            found[step.part] = found.get(step.part, False) or step.action == "reflect"
        return list(found.items())


@dataclass(frozen=True)
class _Sees:
    """How a camera sees the sample, from the report's Jacobian."""

    linear: np.ndarray
    """Micrometres of the stage per pixel: a row for x and one for y, over column and row."""
    offset: np.ndarray
    """Where pixel 0 looks, with the stage where the design was exported."""
    stood: dict[str, float]
    """Where each direction of the stage stood then."""
    focus_at_um: float
    """Where the stage's z has the sample in focus."""
    changes: dict[str, frozenset[Change]]
    """What each direction of the stage changes."""
    per_um_along: float
    """How far a micrometre along the optical axis takes the focus, behind the lens."""
    rest_blur_um: float
    """rms blur on the sensor with the stage there."""
    rest_defocus_um: float
    """How far from the sensor the focus was then, behind the lens."""


class _Build:
    """One setup, being built: every finding about it goes into `problems`."""

    def __init__(self, setup: Setup) -> None:
        """Of `setup`, which has no problem of its own (`Setup.problems`)."""
        self.setup = setup
        self.report = setup.report
        self.problems: list[str] = []

    # ------------------------------------------------------------- what is where

    @cached_property
    def sample(self) -> str:
        """The part that is the sample: what light ends on that is no camera, or passes."""
        found = dict.fromkeys(
            [
                *(p.ends_on.part for p in self.report.sequences.values() if not p.ends_on.device),
                *(
                    step.part
                    for path in self.report.sequences.values()
                    for step in path.parts
                    if step.action == "passes"
                ),
            ]
        )
        if len(found) != 1:
            self.problems.append(
                f"sequences: light reaches {len(found)} samples ({', '.join(found) or 'none'}), "
                "and newswitch runs a report with one"
            )
        return next(iter(found), "")

    def _split(self, path: LightPath) -> tuple[_Way, _Way | None]:
        """`path` up to the sample, and behind it; None, where it ends there."""
        if path.ends_on.device is None:
            return _Way(path.parts), None
        at = [index for index, step in enumerate(path.parts) if step.part == self.sample]
        if not at:
            return _Way(path.parts), None
        return _Way(path.parts[: at[0]]), _Way(path.parts[at[-1] + 1 :])

    @cached_property
    def lighting(self) -> dict[str, _Way]:
        """By light source: its way to the sample."""
        found: dict[str, _Way] = {}
        for name, path in self.report.sequences.items():
            before, behind = self._split(path)
            if path.ends_on.device is not None and behind is None:
                self.problems.append(
                    f"sequences.{name}: it ends on {path.ends_on.device} without passing the sample"
                )
                continue
            source = path.source.device
            assert source is not None  # Report.problems: a source is a light source
            if source in found and found[source].parts() != before.parts():
                self.problems.append(
                    f"sequences.{name}: {source} reaches the sample another way than before; one "
                    "is handled"
                )
            found.setdefault(source, before)
        return found

    @cached_property
    def seeing(self) -> dict[str, tuple[_Way, Coordinates]]:
        """By camera: the way from the sample to it, and what was traced of it."""
        found: dict[str, tuple[_Way, Coordinates]] = {}
        for path in self.report.sequences.values():
            camera = path.ends_on.device
            _, behind = self._split(path)
            if camera is not None and behind is not None and path.coordinates is not None:
                found.setdefault(camera, (behind, path.coordinates))
        return found

    @cached_property
    def names(self) -> dict[tuple[str, str], str]:
        """What each is called: by ``device`` or ``part``, and its name in the report."""
        named = {("part", self.sample): STAGE}
        for device in (*self.report.light_sources(), *self.report.cameras()):
            named["device", device] = _identifier(device)
        for path in self.report.sequences.values():
            for step in path.parts:
                named.setdefault(("part", step.part), _identifier(step.part))
        twice = {cube for cube, count in Counter(named.values()).items() if count > 1}
        for cube in sorted(twice):
            alike = [f"the {kind} {name}" for (kind, name), of in named.items() if of == cube]
            self.problems.append(f"{' and '.join(alike)} would both be called {cube}")
        return named

    # ------------------------------------------------------------- the parts

    def _optic(self, part: str) -> Optic | None:
        found = self.report.optics.get(part)
        if found is None:
            self.problems.append(f"optics: there is no {part!r}, which light passes")
        return found

    def _nearest_lens(self) -> dict[str, float]:
        """The NA of each part that is the first lens behind the sample on a way to a camera: half
        its opening, over its focal length."""
        found: dict[str, float] = {}
        for way, _ in self.seeing.values():
            for part, reflects in way.parts():
                if reflects or not self._is_lens(part):
                    continue
                optic = self.report.optics[part]
                sizes = [
                    (surface.semi_aperture, surface.interaction_model.focal_length)
                    for surface in optic.fragment.surfaces
                    if surface.interaction_model is not None
                ]
                na = next((half / abs(f) for half, f in sizes if half and f), None)
                if na is None:
                    self.problems.append(
                        f"optics.{part}: it is the lens nearest the sample, and the report states "
                        "no focal_length and semi_aperture to take its NA from"
                    )
                else:
                    found[part] = na
                break
        return found

    def _is_lens(self, part: str) -> bool:
        """Whether `part` bends light: a thin lens, or one with a curved surface."""
        optic = self.report.optics.get(part)
        return optic is not None and any(
            (surface.interaction_model is not None and surface.interaction_model.focal_length)
            or (surface.geometry.radius is not None and math.isfinite(surface.geometry.radius))
            for surface in optic.fragment.surfaces
            if surface.response is None
        )

    def _part(self, part: str, reflects: set[bool], na: float | None) -> dict[str, Any] | None:
        """The element of a part, by what it does to light."""
        optic = self._optic(part)
        if optic is None:
            return None
        surfaces = optic.fragment.surfaces
        response = next((s.response for s in surfaces if s.response is not None), None)
        if response is not None and (response.reflect_bands_um or True in reflects):
            return {"kind": "dichroic", "curve": _lets_through(response)}
        if True in reflects:
            if False in reflects:
                self.problems.append(
                    f"optics.{part}: it reflects light and lets light through, and the report does "
                    "not say which (a response)"
                )
            return {"kind": "mirror", "name": part}
        if response is not None:
            return {"kind": "filter", "name": part, "curve": _lets_through(response)}
        if self._is_lens(part):
            models = [s.interaction_model for s in surfaces if s.interaction_model is not None]
            f = next((m.focal_length for m in models if m.focal_length), None)
            return {
                "kind": "lens",
                "name": part,
                **({} if f is None else {"f": _of(f, "mm")}),
                **({} if na is None else {"na": na, "immersion": "air"}),
            }
        return {"kind": "filter", "name": part}  # plain glass

    def _parts(self) -> dict[str, Any]:
        """Every part light passes, as cubes."""
        reflects: dict[str, set[bool]] = defaultdict(set)
        for way in (*self.lighting.values(), *(way for way, _ in self.seeing.values())):
            for part, does in way.parts():
                reflects[part].add(does)
        na = self._nearest_lens()
        return {
            self.names["part", part]: {"element": element}
            for part, ways in reflects.items()
            if (element := self._part(part, ways, na.get(part))) is not None
        }

    def _light(self, name: str, light: LightSource) -> dict[str, Any]:
        power = self.setup.light_sources[name].max_power
        assert power is not None  # Setup.problems
        return {
            "element": {
                "kind": "source",
                "emits": "laser" if light.coherence == "coherent" else "led",
                "spectrum": {"center": _of(light.wavelength_nm, "nm")},
                "max_power": _of(power, "mW"),
            },
            "tunes": {
                "power": {
                    "actuator": _identifier(name),
                    **_numbers("mW", initial=0.0, min=0.0, max=power, step=power / 100.0),
                }
            },
        }

    def _camera(self, name: str) -> dict[str, Any]:
        camera = self.report.cameras()[name]
        across, down = camera.pixelcount
        pitch = _of(camera.pixelpitch_um, "um")
        if camera.exposure_time_ms is None:
            self.problems.append(f"devices.{name}: it has no exposure_time_ms")
        stated = {
            "exposure": camera.exposure_time_ms,
            "gain": camera.gain_db,
            "frame_rate": camera.framerate_per_sec,
        }
        return {
            "element": {
                "kind": "sensor",
                "axes": {
                    "x": {"size": across, "pitch": pitch},
                    "y": {"size": down, "pitch": pitch},
                },
            },
            "tunes": {
                **{tune: _tune(value) for tune, value in stated.items() if value is not None},
                "binning": {"initial": camera.binning, "min": 1, "step": 1},
            },
        }

    # ------------------------------------------------------------- the stage

    @cached_property
    def stage_axes(self) -> dict[str, str]:
        """The axes of the stage by their direction; none, where nothing moves the sample."""
        stages = self.report.stages()
        if len(stages) > 1:
            self.problems.append(
                f"devices: {', '.join(stages)}: newswitch runs a report with one stage"
            )
        axes = {} if not stages else next(iter(stages.values())).axes
        for direction in axes:
            if direction not in ALONG:
                self.problems.append(
                    f"devices.{next(iter(stages))}.axes: newswitch knows the directions "
                    f"{', '.join(ALONG)}, not {direction!r}"
                )
        for name in self.report.axes():
            if name not in axes.values():
                self.problems.append(
                    f"devices.{name}: it is no stage's axis, so nothing says what it moves"
                )
        for path in self.report.sequences.values():
            for name, motor in {} if path.coordinates is None else path.coordinates.motors.items():
                if name in axes.values() and self.sample not in motor.moves:
                    self.problems.append(
                        f"devices.{name}: it moves {', '.join(motor.moves) or 'nothing'}, and "
                        "newswitch runs a report whose stage moves the sample"
                    )
        return {direction: name for direction, name in axes.items() if direction in ALONG}

    def _starts_at(self, direction: str) -> float:
        """Where a direction of the stage is taken to be until its board says: where the design has
        it, z in focus, as far as it goes."""
        travel = self.report.axes()[self.stage_axes[direction]].pos
        sees = next(iter(self.sees.values()), None)
        if sees is None:
            return max(travel.min, min(travel.max, 0.0))
        at = sees.focus_at_um if direction == "z" else sees.stood[direction]
        return max(travel.min, min(travel.max, at))

    def _moves(self) -> dict[str, Any]:
        axes = self.report.axes()
        return {
            direction: {
                "actuator": f"{STAGE}_{direction}",
                "along": ALONG[direction],
                "speed": _of(axes[name].vel.value, "um/s"),
                **_numbers(
                    "um",
                    initial=self._starts_at(direction),
                    min=axes[name].pos.min,
                    max=axes[name].pos.max,
                ),
            }
            for direction, name in self.stage_axes.items()
        }

    # ------------------------------------------------------------- what a camera sees

    @cached_property
    def sees(self) -> dict[str, _Sees]:
        """By camera: how it sees the sample, where the report says."""
        found = {}
        for camera in self.report.cameras():
            if camera not in self.seeing:
                self.problems.append(
                    f"sequences: none ends on {camera} with coordinates, so nothing says where on "
                    "the sample its pixels look"
                )
                continue
            sees = self._sees(camera, self.seeing[camera][1])
            if sees is not None:
                found[camera] = sees
        return found

    def _sees(self, camera: str, traced: Coordinates) -> _Sees | None:
        jacobian = traced.jacobian
        rows = dict(zip(jacobian.rows, np.array(jacobian.values, dtype=float), strict=True))
        columns = {name: index for index, name in enumerate(jacobian.columns)}
        missing = [name for name in self.stage_axes.values() if name not in columns]
        if missing or not {"x", "y"} <= set(self.stage_axes):
            lacking = ", ".join(missing) or "a stage with x and y"
            self.problems.append(
                f"{camera}: its pixels take how the stage moves what it sees, and the report's "
                f"Jacobian lacks {lacking}"
            )
            return None
        at = {direction: columns[name] for direction, name in self.stage_axes.items()}
        sideways = np.array([rows["col"], rows["row"]])
        per_um = sideways[:, [at["x"], at["y"]]]  # pixels, per micrometre of the stage
        if abs(np.linalg.det(per_um)) < 1e-9 or np.linalg.cond(per_um) > 1e3:
            self.problems.append(
                f"{camera}: x and y of the stage move what it sees the same way, so nothing says "
                "how large a pixel is"
            )
            return None
        linear = -np.linalg.inv(per_um)
        stood = {direction: jacobian.reference.input[column] for direction, column in at.items()}
        # optikit counts from the corner of pixel 0, newswitch from its middle.
        seen_at = np.array(traced.at_rest_px) - 0.5
        offset = np.array([stood["x"], stood["y"]]) - linear @ seen_at
        defocus = jacobian.reference.output[jacobian.rows.index("defocus")]
        along = rows["defocus"][at["z"]] if "z" in at else 0.0
        most_sideways = max(np.hypot(*sideways[:, column]) for column in at.values())
        most_along = max(abs(rows["defocus"][column]) for column in at.values())
        changes = {
            direction: frozenset[Change](
                (["position"] if _counts(np.hypot(*sideways[:, column]), most_sideways) else [])
                + (["blur"] if _counts(rows["defocus"][column], most_along) else [])
            )
            for direction, column in at.items()
        }
        return _Sees(
            linear=linear,
            offset=offset,
            stood=stood,
            focus_at_um=stood["z"] - defocus / along if along else stood.get("z", 0.0),
            changes=changes,
            per_um_along=abs(float(along)),
            rest_blur_um=math.hypot(*traced.spot_rms_px) * traced.image.pixelpitch_um,
            rest_defocus_um=abs(defocus),
        )

    def _focus(self, camera: str, na: float, band_nm: float) -> Focus:
        sees = self.sees[camera]
        pixel_um = math.sqrt(abs(np.linalg.det(sees.linear)))
        magnification = self.report.cameras()[camera].pixelpitch_um / pixel_um
        na_on_sensor = na / magnification
        # A cone of light cut off its tip by some way: a disc that much times its NA in radius,
        # whose rms is that over the root of 2.
        blur_per_um_behind = na_on_sensor / math.sqrt(2.0)
        blur_there = sees.rest_defocus_um * blur_per_um_behind
        per_um = sees.per_um_along * blur_per_um_behind
        return Focus(
            na_on_sensor=na_on_sensor,
            depth_of_field_um=band_nm / 1000.0 / na**2,
            # What is left of the blur the design was exported with, once it is in focus.
            spot_um=math.sqrt(max(sees.rest_blur_um**2 - blur_there**2, 0.0)),
            blur_um_per_um=(per_um, per_um),
            at_um=sees.focus_at_um,
        )

    # ------------------------------------------------------------- the light

    def _passes(self, way: _Way, nm: float) -> bool:
        """Whether light of `nm` gets all the way along `way`."""
        for step in way.steps:
            optic = self.report.optics.get(step.part)
            if (
                optic is None
                or step.surface is None
                or step.surface >= len(optic.fragment.surfaces)
            ):
                continue
            response = optic.fragment.surfaces[step.surface].response
            if response is not None and not _lets_by(response, nm, step.action == "reflect"):
                return False
        return True

    def _arriving(self, source: str, way: _Way) -> tuple[str, float] | None:
        """What `source` makes arrive along `way`: its own light (``direct``), or else a dye's
        (``emitted``), and at which wavelength; None, where the way lets neither by."""
        own = self.report.light_sources()[source].wavelength_nm
        if self._passes(way, own):
            return "direct", own
        above = range(math.ceil(own) + 1, math.ceil(own) + EMITS_WITHIN_NM + 1)
        band: list[int] = []
        for nm in above:
            if self._passes(way, nm):
                band.append(nm)
            elif band:
                break  # the first band only: the next is another dye's
        return ("emitted", (band[0] + band[-1]) / 2.0) if band else None

    def _side(self, source: str, way: _Way) -> str:
        """Where the light of `source` comes from, for a camera that sees along `way`: ``epi``,
        through the lens it is seen through, or from the other side."""
        lighting, behind = self.lighting[source].parts(), way.parts()
        shared = bool(lighting and behind) and lighting[-1][0] == behind[0][0]
        return "epi" if shared else "transmitted"

    def _configurations(self) -> Iterator[Configuration]:
        na = self._nearest_lens()
        for camera, sees in self.sees.items():
            way, _ = self.seeing[camera]
            first = next((na[part] for part, _ in way.parts() if part in na), None)
            if first is None:
                continue  # said already
            name = self.names["device", camera]
            x_at, y_at = (
                sees.offset[row] - sees.stood[direction] + self._starts_at(direction)
                for row, direction in enumerate("xy")
            )
            for source in self.lighting:
                arriving = self._arriving(source, way)
                if arriving is None:
                    continue
                kind, band_nm = arriving
                own = self.report.light_sources()[source].wavelength_nm
                side = self._side(source, way)
                called = {
                    ("direct", "epi"): "Reflection",
                    ("direct", "transmitted"): "Brightfield",
                }.get((kind, side), "Fluorescence")
                yield Configuration(
                    detector=name,
                    channel=f"{called} {own:g} nm",
                    light=self.names["device", source],
                    description=f"{source} {own:g} nm · {side} · {band_nm:g} nm · {camera}",
                    slots={},
                    sample=STAGE,
                    kind=kind,  # type: ignore[arg-type]
                    band_nm=band_nm,
                    pixel_to_stage=(
                        (*map(float, sees.linear[0]), float(x_at)),
                        (*map(float, sees.linear[1]), float(y_at)),
                    ),
                    axes={
                        f"{STAGE}.{direction}": tuple(
                            1.0 if way == ALONG[direction] else 0.0 for way in ("x", "y", "axis")
                        )
                        for direction in self.stage_axes
                    },
                    focus=self._focus(camera, first, band_nm),
                )

    # ------------------------------------------------------------- the wiring

    def _hardware(self) -> dict[str, Any]:
        report, setup = self.report, self.setup
        boards = {}
        for name in report.boards():
            wired = report.connection_of(name)
            if wired is None or not isinstance(wired[1], CanopenConnection):
                self.problems.append(f"devices.{name}: newswitch reaches a board by CANopen only")
                continue
            can, added = wired[1].transport, setup.boards[name]
            boards[_identifier(name)] = {
                "transport": "canopen",
                "interface": can.interface,
                "bitrate": can.bitrate,
                # The Waveshare adapter is a serial port, SocketCAN an interface of the system.
                "channel" if can.interface == "socketcan" else "port": can.selectors.channel,
                "allow_motion": setup.allow_motion,
                **{
                    f"node_{what}": node
                    for what, node in added.nodes.model_dump(exclude_none=True).items()
                },
                **self._motors(),
                **({} if added.firmware is None else {"firmware": added.firmware}),
            }
        return {
            "boards": boards,
            "actuators": {**self._steppers(), **self._light_outputs()},
            "cameras": {
                self.names["device", name]: self._opened(name) for name in report.cameras()
            },
        }

    def _output(self, device: str) -> tuple[str, int] | None:
        """The board `device` is on, and which output of it."""
        wired = self.report.connection_of(device)
        if wired is None or not isinstance(wired[1], DirectConnection):
            self.problems.append(
                f"devices.{device}: newswitch drives it as an output of a board only"
            )
            return None
        return _identifier(wired[0]), wired[1].selectors.id

    def _motors(self) -> dict[str, Any]:
        """The node map of the stage's axes, and how each homes."""
        found: dict[str, Any] = {"homing": {}}
        for name in self.stage_axes.values():
            output, added = self._output(name), self.setup.axes[name]
            if output is None:
                continue
            axis = STEPPER_ID_TO_AXIS[output[1]]
            found[f"node_{axis.lower()}"] = added.node
            found[f"sub_{axis.lower()}"] = added.sub
            found["homing"][axis] = added.homing
        return found

    def _steppers(self) -> dict[str, Any]:
        axes = self.report.axes()
        return {
            f"{STAGE}_{direction}": {
                "driver": "uc2.stepper",
                "board": output[0],
                "axis": STEPPER_ID_TO_AXIS[output[1]],
                "steps_per_um": axes[name].steps_per_um,
                "zero_um": self._counts_from(name),
            }
            for direction, name in self.stage_axes.items()
            if (output := self._output(name)) is not None
        }

    def _counts_from(self, name: str) -> float:
        """Where on the axis `name` its motor's 0 is taken to be: the end of its travel it homes to.
        One that is not homed counts from wherever it stood, which is taken to be the design's 0."""
        direction = self.setup.axes[name].homing.direction
        if direction is None:
            return 0.0
        axis = self.report.axes()[name]
        # `direction` is in steps: where the stage goes then is by the sign of steps_per_um.
        return axis.pos.max if direction * axis.steps_per_um > 0.0 else axis.pos.min

    def _light_outputs(self) -> dict[str, Any]:
        return {
            _identifier(name): {
                "driver": "uc2.laser",
                "board": output[0],
                "channel": added.channel,
                "pwm_max": added.pwm_max,
                "node": added.node,
            }
            for name, added in self.setup.light_sources.items()
            if (output := self._output(name)) is not None
        }

    def _opened(self, name: str) -> dict[str, Any]:
        """How a camera is opened: the one the setup picks, or else the one of the report's name."""
        wired = self.report.connection_of(name)
        if wired is None or not isinstance(wired[1], CameraConnection):
            self.problems.append(
                f"devices.{name}: newswitch opens a camera on a USB or GigE port only"
            )
            return {}
        added = self.setup.cameras[name]
        picked = added.serial_number is not None or added.index is not None
        stated = {
            "protocol": wired[1].protocol,
            "vendor": self.report.cameras()[name].manufacturer,
            "serial_number": added.serial_number,
            "index": added.index,
            "user_name": None if picked else wired[1].selectors.user_defined_name,
            "buffer_size": added.buffer_size,
            "store_image_data": added.store_image_data,
            "vendor_options": added.vendor_options,
        }
        return {key: value for key, value in stated.items() if value is not None}

    # ------------------------------------------------------------- all of it

    def _edges(self) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        """The light's hops from cube to cube: to the sample, and from it to the cameras."""
        ways = [way for way, _ in self.seeing.values()]
        illumination = []
        for source, way in self.lighting.items():
            side = (
                "epi" if any(self._side(source, seen) == "epi" for seen in ways) else "transmitted"
            )
            hops = [(self.names["device", source], None), *self._hops(way)]
            illumination.append((hops, STAGE, side))
        detection = [
            ([(STAGE, None), *self._hops(way)], self.names["device", camera], None)
            for camera, (way, _) in self.seeing.items()
        ]
        return _edges(illumination), _edges(detection)

    def _hops(self, way: _Way) -> list[_Hop]:
        return [
            (
                self.names["part", part],
                "reflect" if reflects else ("transmit" if self._splits(part) else None),
            )
            for part, reflects in way.parts()
        ]

    def _splits(self, part: str) -> bool:
        """Whether light can leave `part` two ways: a dichroic."""
        optic = self.report.optics.get(part)
        return optic is not None and any(
            s.response is not None and s.response.reflect_bands_um for s in optic.fragment.surfaces
        )

    def data(self) -> dict[str, Any]:
        """The instrument, as a description would state it."""
        cubes: dict[str, Any] = {}
        for name, light in self.report.light_sources().items():
            cubes[self.names["device", name]] = self._light(name, light)
        cubes[STAGE] = {"element": {"kind": "sample"}, "moves": self._moves()}
        cubes |= self._parts()
        for name in self.report.cameras():
            cubes[self.names["device", name]] = self._camera(name)
        illumination, detection = self._edges()
        return {
            "spec": f"{SPEC}v0",
            "name": self.setup.name,
            "folder": self.setup.folder,
            "design": self.setup.design_hash(),
            "cubes": cubes,
            "illumination": illumination,
            "detection": detection,
            "hardware": self._hardware(),
            "ui": self.setup.ui,
        }

    def predictions(self) -> Predictions:
        """What the report's trace says the optics do."""
        configurations = tuple(self._configurations())
        roles: dict[tuple[str, str], dict[str, frozenset[Change]]] = {}
        influences = {}
        for camera, sees in self.sees.items():
            name = self.names["device", camera]
            influences[name] = frozenset({f"{name}.binning"})
            roles[name, STAGE] = {
                **{f"{STAGE}.{direction}": does for direction, does in sees.changes.items()},
                **{
                    f"{one.light}.power": frozenset[Change]({"light", "colour"})
                    for one in configurations
                    if one.detector == name
                },
                f"{name}.exposure": frozenset({"light"}),
                f"{name}.binning": frozenset({"blur", "pixels"}),
                **(
                    {f"{name}.gain": frozenset({"light"})}
                    if self.report.cameras()[camera].gain_db is not None
                    else {}
                ),
            }
        return Predictions(
            design=self.setup.design_hash(),
            generator=f"optikit-report {self.report.version}",
            configurations=configurations,
            influences=influences,
            roles=roles,
            reference={
                f"{STAGE}.{direction}": sees.stood[direction]
                for sees in self.sees.values()
                for direction in "xy"
            },
        )


def _counts(what: float, most: float) -> bool:
    """Whether an axis does enough of something to be said to do it."""
    return most > 0.0 and abs(what) >= COUNTS_FROM * most


def _numbers(unit: str, **stated: float) -> dict[str, str]:
    """A variable's numbers, each with its unit."""
    return {key: _of(value, unit) for key, value in stated.items()}


def _tune(stated: Quantity) -> dict[str, str]:
    """What a camera can be set to, as its tune."""
    numbers = {"initial": stated.value, "min": stated.min, "max": stated.max, "step": stated.inc}
    return _numbers(stated.unit, **{k: value for k, value in numbers.items() if value is not None})


def _within(nm: float, bands_um: Iterable[tuple[float, float]]) -> bool:
    return any(low * 1000.0 <= nm <= high * 1000.0 for low, high in bands_um)


def _lets_by(response: Response, nm: float, reflected: bool) -> bool:
    """Whether a coating sends light of `nm` on: through, or back where the path is `reflected`."""
    if response.transmit_bands_um:
        through = _within(nm, response.transmit_bands_um)
    elif response.reflect_bands_um:
        through = not _within(nm, response.reflect_bands_um)
    else:
        return True
    return through != reflected


def _lets_through(response: Response) -> dict[str, Any] | None:
    """What a coating lets through, as a curve: all of its bands and nothing beside them, as optikit
    traced it. None, where the report names no band."""
    if response.transmit_bands_um:
        bands = [
            {
                "center": _of((low + high) * 500.0, "nm"),
                "width": _of((high - low) * 1000.0, "nm"),
            }
            for low, high in response.transmit_bands_um
        ]
        steep = {"peak": 1.0, "edge": "0.0 nm"}
        if len(bands) == 1:
            return {"type": "bandpass", **bands[0], **steep}
        return {"type": "multiband", "bands": bands, **steep}
    if response.reflect_bands_um:
        points = [
            (edge * 1000.0, share)
            for low, high in sorted(response.reflect_bands_um)
            for edge, share in ((low, 1.0), (low, 0.0), (high, 0.0), (high, 1.0))
        ]
        return {"type": "table", "points": points}
    return None


def _edges(ways: Iterable[tuple[list[_Hop], str, str | None]]) -> list[dict[str, Any]]:
    """The edges of light paths, each its hops, where it ends and the side it lands from there.

    Where paths meet in a cube and part again, an edge says which way its light came in, so that no
    path is taken for another's (`Edge.came_from`).
    """
    hops: dict[tuple[str | None, str, str | None, str, str | None], None] = {}
    for way, end, side in ways:
        before = None
        cubes = [cube for cube, _ in way] + [end]
        for index, (cube, via) in enumerate(way):
            last = index == len(way) - 1
            hops[before, cube, via, cubes[index + 1], side if last else None] = None
            before = cube
    entered: dict[str, set[str | None]] = defaultdict(set)
    left: dict[str, set[tuple[str | None, str]]] = defaultdict(set)
    for before, cube, via, after, _ in hops:
        entered[cube].add(before)
        left[cube].add((via, after))
    edges: dict[tuple[tuple[str, str], ...], None] = {}
    for before, cube, via, after, side in hops:
        told = before if len(entered[cube]) > 1 and len(left[cube]) > 1 else None
        stated = {"from": cube, "to": after, "via": via, "side": side, "came_from": told}
        edges[tuple((key, value) for key, value in stated.items() if value is not None)] = None
    return [dict(edge) for edge in edges]


def microscope_of(setup: Setup) -> tuple[Instrument, Predictions]:
    """`setup`, whose own problems were refused before (`load_setup`), as what newswitch runs and
    what its optics do.

    Raises:
        SpecError: newswitch cannot run what it describes, or the report does not say what running
            it needs. Every problem is listed.
    """
    where = str(setup.folder / SETUP_FILE)
    build = _Build(setup)
    data = build.data()
    predictions = build.predictions()
    if build.problems:
        raise SpecError(f"{where}: " + "; ".join(dict.fromkeys(build.problems)))
    instrument = instrument_of(data, where)
    if unknown := predictions.unknown_to(instrument):
        raise SpecError(f"{where}: " + "; ".join(unknown))
    return instrument, predictions


def names_in(setup: Setup) -> Mapping[str, str]:
    """What each device of the report is called in newswitch, for what shows both."""
    build = _Build(setup)
    return {
        **{name: cube for (kind, name), cube in build.names.items() if kind == "device"},
        **{name: f"{STAGE}.{direction}" for direction, name in build.stage_axes.items()},
    }
