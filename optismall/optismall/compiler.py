"""Work out what the microscope does, from what it is made of.

Traces every light path to each detector, one per light that makes a channel there and combination
of what the swaps can put in place, at the wavelength that light arrives at: what newswitch answers
from (`optismall.predictions` writes it into ``predictions.yml``), and what the twin renders from
(`Traced`, with what each source's light goes through, for any sample). Nudging every
variable to see what changes (`impacts`) says what impacts what, with a size, and nothing declares
it; only `optismall.check` asks that.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

import numpy as np
from newswitch.instrument.predict import (
    Answer,
    Channel,
    Compiled,
    Configuration,
    Focus,
    Image,
    Linear,
    assemble,
    live_light,
    state_key,
)
from newswitch.instrument.predictions import NOTHING
from newswitch.instrument.spec import Instrument, Source, Variable

from optismall import tracing
from optismall.naming import Naming, library_naming, named

#: How much of a change counts: below these, a nudge did not matter.
TOLERANCES = {
    "position": 0.1,
    "scale": 0.25,
    "blur": 0.25,
    "colour": 1.0,
    "light": 0.01,
    "pixels": 1.0,
    "sample": 1.0,
}


def _mounted(element: Any, pixel_x: float, pixel_y: float) -> Linear:  # noqa: ANN401
    """A pixel on the sample, as the way a detector's `element` is mounted turns and mirrors it."""
    pixel_x *= -1.0 if getattr(element, "flip", None) == "x" else 1.0
    pixel_y *= -1.0 if getattr(element, "flip", None) == "y" else 1.0
    rotation = getattr(element, "rotation", None)
    if not rotation:
        return ((pixel_x, 0.0), (0.0, pixel_y))
    cos, sin = math.cos(math.radians(rotation)), math.sin(math.radians(rotation))
    return ((cos * pixel_x, -sin * pixel_y), (sin * pixel_x, cos * pixel_y))


def _on_the_stage(
    instrument: Instrument, detector: str, found: tracing.Imaging
) -> tuple[Linear, tuple[float, float]]:
    """A pixel of `detector` on the stage, unbinned, and how far beside the stage's position the
    middle of its sensor looks, in micrometres."""
    *_, axis_y, axis_x = instrument.detector_axes(detector)
    flip = -1.0 if found.reflections % 2 else 1.0
    linear = _mounted(
        instrument.cubes[detector].element,
        axis_x.step / (found.magnification * flip),
        axis_y.step / found.magnification,
    )
    # Where the optics send the image on the sensor: the pixel in its middle looks that far aside.
    aside = found.shift_x_um / axis_x.step, found.shift_y_um / axis_y.step
    beside_x, beside_y = (-(row[0] * aside[0] + row[1] * aside[1]) for row in linear)
    return linear, (beside_x, beside_y)


def _sample_at(instrument: Instrument, sample: str, state: Mapping[str, Any]) -> list[float]:
    """Where `sample`'s stage is along x and y under `state`, in micrometres."""
    at = [0.0, 0.0]
    for variable in instrument.cubes[sample].variables.values():
        if variable.verb == "moves" and variable.along in ("x", "y"):
            at["xy".index(variable.along)] += float(state[variable.name])
    return at


def _lights(
    instrument: Instrument,
    detector: str,
    state: Mapping[str, Any],
    grid: np.ndarray,
) -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, Any]]]:
    """The channels the sources make at `detector` under `state` (`reach`), and what each source
    makes arrive there on the reference sample."""
    found, reached = _through(instrument, detector, state, grid)
    return reached, {
        source: tracing.reference_coupling(transfer, reached.get(source), grid)
        for source, transfer in found.items()
    }


def _light_on(
    instrument: Instrument,
    detector: str,
    state: Mapping[str, Any],
    reached: Mapping[str, dict[str, Any]],
    coupling: Mapping[str, dict[str, Any]],
) -> str | None:
    """Which of the lights that make a channel `detector`'s image is of (`predict.live_light`)."""
    if len(reached) < 2:
        return next(iter(reached), None)
    first = next(iter(reached.values()))["band_nm"]
    linear, _ = _on_the_stage(
        instrument, detector, tracing.imaging(instrument, detector, state, first)
    )
    making = {light: coupling[light] for light in reached}
    return live_light(instrument, detector, state, making, linear)


def traced_light(instrument: Instrument, detector: str, state: Mapping[str, Any]) -> str | None:
    """The light `detector`'s image is of under `state`: none, where no light makes a channel."""
    if instrument.sample_of(detector, state) is None:
        return None
    reached, coupling = _lights(instrument, detector, state, tracing.wavelengths(instrument))
    return _light_on(instrument, detector, state, reached, coupling)


def traced_answer(
    instrument: Instrument, detector: str, state: Mapping[str, Any], light: str | None = None
) -> Answer:
    """What `detector` sees under `state`, tracing it: at the wavelength of `light`, or of what is
    on.

    Raises:
        Dark: The switches send no light to it under `state`.
    """
    reached, coupling = _lights(instrument, detector, state, tracing.wavelengths(instrument))
    if light not in reached:
        light = _light_on(instrument, detector, state, reached, coupling)
    wavelength = _wavelength(instrument, detector, state, reached, light)
    found = tracing.imaging(instrument, detector, state, wavelength)
    linear, beside = _on_the_stage(instrument, detector, found)
    x, y = _sample_at(instrument, instrument.seen_sample(detector, state), state)
    image = Image(
        linear=linear,
        centre=(x + beside[0], y + beside[1]),
        na_on_sensor=found.numerical_aperture,
        spot_um=found.spot_center_um,
        in_focus_um=found.spot_center_um,
        corner_light=found.relative_illumination,
        distortion_percent=found.distortion_percent,
    )
    return assemble(instrument, detector, state, image, coupling)


def traced_or_dark(
    instrument: Instrument, detector: str, state: Mapping[str, Any], light: str | None = None
) -> Answer | None:
    """What `detector` sees under `state`, or None where the switches send no light to it."""
    if instrument.sample_of(detector, state) is None:
        return None
    return traced_answer(instrument, detector, state, light)


def changes_between(
    instrument: Instrument,
    detector: str,
    state: Mapping[str, Any],
    before: Answer | None,
    after_state: Mapping[str, Any],
) -> dict[str, float]:
    """What going from `state`, where `detector` saw `before`, to `after_state` changes for it.

    Besides what `difference` measures, ``sample``: a switch that makes it see another sample, or
    none, or one where it saw none. Both are traced in the same light, as long as that still makes a
    channel: turning another one on changes the light, and not how large a pixel is.
    """
    after = traced_or_dark(
        instrument, detector, after_state, traced_light(instrument, detector, state)
    )
    if before is None and after is None:
        return {}
    if before is None or after is None:
        return {"sample": 1.0}
    found = difference(before, after)
    if instrument.sample_of(detector, state) != instrument.sample_of(detector, after_state):
        found["sample"] = 1.0
    return found


#: How much of a dye's emission the way to a detector must let through somewhere for the dye to
#: be seen there.
EMISSION_PASSES = 0.05


def _passed(
    instrument: Instrument, detector: str, state: Mapping[str, Any], grid: np.ndarray
) -> np.ndarray:
    """The most any open way from the sample to `detector` lets through, at each wavelength."""
    sample = instrument.seen_sample(detector, state)
    passed = np.zeros(grid.shape)
    for route in instrument.open_routes(instrument.detection, sample, detector, state):
        curve = np.ones(grid.shape)
        for edge in route:
            curve = curve * tracing.transmission(
                instrument.cubes[edge.source].element_at(state), edge.via, grid
            )
        passed = np.maximum(passed, curve)
    return passed


def reach(
    instrument: Instrument,
    detector: str,
    source: str,
    state: Mapping[str, Any],
    found: tracing.Transfer,
    grid: np.ndarray,
    naming: Naming | None = None,
) -> dict[str, Any] | None:
    """Whether `source` makes a channel at `detector`, from the design alone, and of what kind.

    ``direct``: light landing on the sample from the detector's side or through it, of which the
    way to the detector lets through at least `Naming.blocked_below` of the source's own (a
    reflection, a brightfield). ``emitted``: a dye of the naming's (`channel_names.yml`) excited
    by one of the source's lines, whose emission the way lets through at least `EMISSION_PASSES`
    of somewhere. With its band: the mean of what arrives, for a direct one; of what the way passes
    of those dyes' emission, for an emitted one. None: no channel, whatever is on the sample.
    """
    rules = naming or library_naming()
    if not found.lit or sum(float(on.sum()) for _, on in found.lit) <= 0.0:
        return None
    emitter = instrument.cubes[source].element_at(state)
    assert isinstance(emitter, Source)
    wide = np.arange(rules.spectrum[0], rules.spectrum[1] + 1.0, 1.0)
    passed = _passed(instrument, detector, state, wide)
    own = np.sum(
        [tracing.gaussian(wide, line.center, line.width) for line in emitter.spectrum], axis=0
    )
    own = own / own.sum()
    sides = {side for side, _ in found.lit}
    if sides & {"epi", "transmitted"} and float((own * passed).sum()) >= rules.blocked_below:
        arriving = sum(on for side, on in found.lit if side in ("epi", "transmitted"))
        through = sum(arriving * route for route in found.detection)
        total = float(np.sum(through))
        if total > 0.0:
            return {
                "kind": "direct",
                "band_nm": float((through * grid).sum() / total),
                "dyes": (),
                "excitation": (),
                "emission": (),
            }
    dyes = [
        dye
        for dye in rules.dyes
        if any(dye.excitation[0] <= line.center <= dye.excitation[1] for line in emitter.spectrum)
        and float(passed[(wide >= dye.emission[0]) & (wide <= dye.emission[1])].max(initial=0.0))
        >= EMISSION_PASSES
    ]
    if not dyes:
        return None
    windows = np.zeros(wide.shape)
    for dye in dyes:
        windows = np.maximum(windows, (wide >= dye.emission[0]) & (wide <= dye.emission[1]))
    seen = passed * windows
    return {
        "kind": "emitted",
        "band_nm": float((seen * wide).sum() / seen.sum()),
        "dyes": tuple(dye.name for dye in dyes),
        "excitation": tuple(dye.excitation for dye in dyes),
        "emission": tuple(dye.emission for dye in dyes),
    }


def _through(
    instrument: Instrument, detector: str, state: Mapping[str, Any], grid: np.ndarray
) -> tuple[dict[str, tracing.Transfer], dict[str, dict[str, Any]]]:
    """What each source's light goes through to `detector` under `state`, and the channels the
    sources make there."""
    found = tracing.transfer(instrument, detector, state, grid)
    reached = {
        source: found_reach
        for source, transfer in found.items()
        if (found_reach := reach(instrument, detector, source, state, transfer, grid)) is not None
    }
    return found, reached


def _wavelength(
    instrument: Instrument,
    detector: str,
    state: Mapping[str, Any],
    reached: Mapping[str, Mapping[str, Any]],
    light: str | None,
) -> float:
    """What the path of `light` to `detector` is traced at: the mean of what arrives there, or where
    no light makes a channel, what the path passes."""
    if light is None:
        return tracing.design_wavelength(instrument, detector, state)
    return float(reached[light]["band_nm"])


#: How far from focus a detector's blur per micrometre is measured.
_FOCUS_NUDGE_UM = 100.0


def _focus(
    instrument: Instrument,
    detector: str,
    state: Mapping[str, Any],
    wavelength: float,
    errors: tracing.Errors,
) -> Focus:
    """How sharp what is in focus is, and how blur grows with the distance from there: on each
    side of focus on its own, as a real lens does not blur alike before and behind it."""

    def spot(defocused_um: float) -> float:
        found = tracing.imaging(instrument, detector, state, wavelength, errors, defocused_um)
        return found.spot_center_um

    sharp = spot(0.0)

    def per_um(defocused_um: float) -> float:
        return math.sqrt(max(spot(defocused_um) ** 2 - sharp**2, 0.0)) / _FOCUS_NUDGE_UM

    found = tracing.imaging(instrument, detector, state, wavelength, errors)
    return Focus(
        na_on_sensor=found.numerical_aperture,
        depth_of_field_um=tracing.depth_of_field_um(instrument, detector, state, wavelength),
        spot_um=sharp,
        blur_um_per_um=(per_um(_FOCUS_NUDGE_UM), per_um(-_FOCUS_NUDGE_UM)),
    )


def _axes(
    instrument: Instrument,
    detector: str,
    state: Mapping[str, Any],
    wavelength: float,
    errors: tracing.Errors,
) -> tuple[dict[str, tuple[float, float, float]], dict[str, Linear]]:
    """What each move does to what `detector` sees, per micrometre: how far it takes it along the
    stage's x, y and the optical axis; and, of those that change it, how large a pixel is.

    What moves the sample takes it one for one, along its own way, and what moves a light sheet takes
    the plane that is seen the other way. Anything on the way to the detector is moved by a step and
    traced.
    """
    sample = instrument.seen_sample(detector, state)
    axes: dict[str, tuple[float, float, float]] = {}
    for name, variable in instrument.cubes[sample].variables.items():
        if variable.verb == "moves":
            along = ("x", "y", "axis").index(variable.along)
            axes[variable.name] = (float(along == 0), float(along == 1), float(along == 2))
    for variable in instrument.sheet_moves(sample):
        axes[variable.name] = (0.0, 0.0, -1.0)
    on_the_way = {
        cube
        for route in instrument.detection_routes(detector, state)
        for edge in route
        for cube in (edge.source, edge.target)
    } - {sample}
    start = tracing.imaging(instrument, detector, state, wavelength, errors)
    linear, beside = _on_the_stage(instrument, detector, start)
    per_um: dict[str, Linear] = {}
    for name, variable in instrument.variables.items():
        if variable.verb != "moves" or variable.cube not in on_the_way:
            continue
        step = variable.step
        assert step is not None
        moved = tracing.imaging(
            instrument, detector, {**state, name: state[name] + step}, wavelength, errors
        )
        linear_then, beside_then = _on_the_stage(instrument, detector, moved)
        rates = (
            (beside_then[0] - beside[0]) / step,
            (beside_then[1] - beside[1]) / step,
            (moved.focus_um - start.focus_um) / step,
        )
        if any(abs(rate) > NOTHING for rate in rates):
            axes[name] = rates
        (xx, xy), (yx, yy) = (
            tuple((after - before) / step for before, after in zip(*rows))
            for rows in zip(linear, linear_then)
        )
        if any(abs(change) > NOTHING for change in (xx, xy, yx, yy)):
            per_um[name] = ((xx, xy), (yx, yy))
    return axes, per_um


def _configurations(
    instrument: Instrument,
    detector: str,
    state: Mapping[str, Any],
    grid: np.ndarray,
    errors: tracing.Errors,
) -> tuple[list[Configuration], dict[str, tracing.Transfer]]:
    """Every light path to `detector` under the swaps of `state`, where everything starts: one for
    each light that makes a channel there, or one of no light, so that its pixels are somewhere; and
    what each source's light goes through."""
    through, reached = _through(instrument, detector, state, grid)
    sample = instrument.seen_sample(detector, state)
    slots = {v.name: state[v.name] for v in instrument.variables.values() if v.verb == "swaps"}
    *_, axis_y, axis_x = instrument.detector_axes(detector)
    middle = (axis_x.size - 1) / 2.0, (axis_y.size - 1) / 2.0
    at = _sample_at(instrument, sample, state)
    found = []
    for light in reached or (None,):
        wavelength = _wavelength(instrument, detector, state, reached, light)
        imaging = tracing.imaging(instrument, detector, state, wavelength, errors)
        linear, beside = _on_the_stage(instrument, detector, imaging)
        row_x, row_y = (
            (*row, at[way] + beside[way] - row[0] * middle[0] - row[1] * middle[1])
            for way, row in enumerate(linear)
        )
        axes, per_um = _axes(instrument, detector, state, wavelength, errors)
        of_light: dict[str, Any] = {}
        if light is not None:
            reach = reached[light]
            channel = Channel(light, detector, 0.0, reach["band_nm"], sample, {}, (0.0, 0.0))
            name, description = named(instrument, channel, state)
            made = tracing.reference_coupling(through[light], reach, grid)
            of_light = {
                "channel": name,
                "description": description,
                "kind": reach["kind"],
                "dyes": reach["dyes"],
                "band_nm": reach["band_nm"],
                "signal": {
                    **{key: made[key] for key in ("field_um", "spot", "sheet") if key in made},
                    "electrons_per_mw_ms": {
                        "total": made["electrons_per_mw_ms"],
                        **made.get("colors", {}),
                    },
                },
            }
        found.append(
            Configuration(
                detector=detector,
                light=light,
                slots=slots,
                sample=sample,
                pixel_to_stage=(row_x, row_y),
                axes=axes,
                pixel_to_stage_per_um=per_um,
                focus=_focus(instrument, detector, state, wavelength, errors),
                corner_light=imaging.relative_illumination,
                distortion_percent=imaging.distortion_percent,
                **of_light,
            )
        )
    return found, through


def difference(before: Answer, after: Answer) -> dict[str, float]:
    """How far two answers apart are, in what each kind of change is measured in.

    Position, scale and blur are in pixels on the sensor, so that the same tolerance means the same
    thing for every detector; colour is in nanometres, light is a fraction, and pixels counts how
    many columns the image gained or lost.
    """
    half_width = before.size[0] / 2.0
    pixel = math.hypot(before.pixel_to_stage[0][0], before.pixel_to_stage[1][0])
    # Binning makes other pixels, exactly: that is no change of what the optics do.
    regridded = before.size != after.size
    # A turn or a flip of the image changes a pixel's direction, not its size: that counts too.
    scale = (
        0.0
        if regridded
        else max(
            abs(new - old)
            for was, now in zip(before.pixel_to_stage, after.pixel_to_stage)
            for old, new in zip(was, now)
        )
        / pixel
    )
    changes = {
        "pixels": float(abs(before.size[0] - after.size[0])),
        "position": max(
            abs(after.centre[0] - before.centre[0]), abs(after.centre[1] - before.centre[1])
        )
        / pixel,
        "scale": scale * half_width,
        "blur": abs(after.spot_px - before.spot_px),
        "colour": abs((after.band_nm or 0.0) - (before.band_nm or 0.0)),
        "light": abs(after.light - before.light) / max(before.light, 1.0),
    }
    return {name: size for name, size in changes.items() if size >= TOLERANCES[name]}


def nudge_of(variable: Variable) -> float:
    """How far to move a variable to see what it does: a part of its range, not its finest step.

    A piezo's 10 nm step changes nothing a detector can tell, and it is still what focuses.
    """
    assert variable.step is not None
    if variable.min is not None and variable.max is not None:
        return max(variable.step, (variable.max - variable.min) / 20.0)
    return variable.step * 10.0


def impacts(instrument: Instrument, state: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Nudge every variable, and report what changed for each detector."""
    rows = []
    for name, variable in instrument.variables.items():
        if variable.verb == "swaps":
            nudges = [slot for slot in variable.slots if slot != state[name]]
        else:
            assert variable.step is not None
            nudges = [state[name] + variable.step]
        for nudge in nudges:
            for detector in instrument.detectors():
                changes = changes_between(
                    instrument,
                    detector,
                    state,
                    traced_or_dark(instrument, detector, state),
                    {**state, name: nudge},
                )
                rows.append(
                    {
                        "variable": name,
                        "verb": variable.verb,
                        "nudge": nudge,
                        "detector": detector,
                        "changes": changes,
                    }
                )
    return rows


def influences(instrument: Instrument) -> dict[str, frozenset[str]]:
    """What a calibration of each detector depends on: the variables found to change its pixels.

    A pixel's size or direction, or how many pixels there are, measured under every combination of
    swaps. Where the image lands too, for a swap: a move shifts the image by what it is for, while
    a swap that shifts it puts the same pixel somewhere else; and which sample it is of, for a
    switch: a calibration on one sample is none on another, however alike the two objectives.
    """
    found: dict[str, set[str]] = {detector: set() for detector in instrument.detectors()}
    for state in instrument.swap_states():
        for detector in instrument.detectors():
            before = traced_or_dark(instrument, detector, state)
            for name, variable in instrument.variables.items():
                if variable.verb == "swaps":
                    nudges = [slot for slot in variable.slots if slot > state[name]]
                    matter = {"scale", "pixels", "position", "sample"}
                elif before is None:
                    continue
                else:
                    nudges = [state[name] + nudge_of(variable)]
                    matter = {"scale", "pixels"}
                for nudge in nudges:
                    changed = changes_between(
                        instrument, detector, state, before, {**state, name: nudge}
                    )
                    if matter & set(changed):
                        found[detector].add(name)
    return {detector: frozenset(names) for detector, names in found.items()}


#: Builds a source's coupling at a detector from what its light goes through: what a sample does.
Couple = Callable[[tracing.Transfer], Mapping[str, Any]]


@dataclass(frozen=True)
class Traced(Compiled):
    """What the compiler found, as a run answers from it, and besides what each source's light
    goes through on its way to each detector (`transfer`, on the spectrum `grid`): so that a
    simulator can say what its sample does with it (`answer`'s ``couple``)."""

    transfer: Mapping[str, Mapping[str, Mapping[str, tracing.Transfer]]] = field(
        default_factory=dict, compare=False, repr=False
    )
    grid: np.ndarray = field(default_factory=lambda: np.zeros(0), compare=False, repr=False)

    def answer(
        self,
        detector: str,
        state: Mapping[str, Any],
        *,
        light: str | None = None,
        couple: Couple | None = None,
        coupling: Mapping[str, Mapping[str, Any]] | None = None,
        depth_um: float | None = None,
    ) -> Answer:
        """What `detector` sees under `state`: on the reference sample, or on one that does what
        `couple` says with the light that lands on it."""
        if couple is not None:
            found = self.transfer[state_key(self.instrument, state)][detector]
            coupling = {source: couple(transfer) for source, transfer in found.items()}
        return super().answer(detector, state, light=light, coupling=coupling, depth_um=depth_um)


def compile_instrument(
    instrument: Instrument,
    errors: tracing.Errors | None = None,
    wavelengths: np.ndarray | None = None,
) -> Traced:
    """What `instrument` does, for every light path to each detector: whatever is on its samples.

    With `errors`, what a microscope with those errors really does, so that a simulator can render
    it; with `wavelengths`, on that spectrum (one holding what a simulated sample emits). Those are
    passed in: the compiler itself knows only the description.
    """
    applied = errors or tracing.Errors()
    grid = tracing.wavelengths(instrument) if wavelengths is None else wavelengths
    configurations: list[Configuration] = []
    transfer: dict[str, dict[str, dict[str, tracing.Transfer]]] = {}
    for state in instrument.swap_states():
        passing = transfer[state_key(instrument, state)] = {}
        for detector in instrument.detectors():
            if instrument.sample_of(detector, state) is None:
                continue  # the switches send its light elsewhere: it sees nothing to trace
            found, passing[detector] = _configurations(instrument, detector, state, grid, applied)
            configurations += found
    return Traced(instrument, tuple(configurations), transfer=transfer, grid=grid)
