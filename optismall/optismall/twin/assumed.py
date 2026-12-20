"""What the twin of a setup from an optikit report makes up, as the report does not say it.

A report says where on the sample each pixel of a camera looks, and how sharp. Not how much light
arrives there, how the camera counts it, or what lies on the stage. Without those there is no image,
so the twin assumes all three: here and nowhere else, and for its images alone. newswitch is told
none of it (`newswitch.instrument.from_report`), so it knows as little of a channel's brightness as
on the rig.

Its images are therefore right about where things are and how sharp they are, which is what focus,
calibration, the stage and an acquisition go by. They say nothing about how bright a channel will be.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, replace
from typing import Any

from newswitch.instrument.predict import Compiled, Configuration, Electrons, Signal
from newswitch.instrument.predictions import Predictions
from newswitch.instrument.spec import (
    Element,
    Instrument,
    SampleHolder,
    Sensor,
)

#: What lies on every stage, as a description would state it, and what it is called.
SAMPLE = "beads"
#: Small beads, 1000 of them in a square millimetre: some ninety in a field of 370 x 250 um. What
#: they let through and reflect is not used: `WELL_FILLED` says how bright they are.
BEADS: dict[str, Any] = {
    "transmit": 1.0,
    "reflect": 1.0,
    "pattern": {
        "beads": 36_000,
        "radius": "1 um",
        "depth": "2 um",
        "extent": "6 mm",
        "resolution": "0.5 um",
    },
}
#: How a camera counts: as the library's typical scientific CMOS does (``readouts/scmos.yml``).
READOUT = "scmos"
#: How much of a pixel's well each light fills, at its full power and the exposure the camera starts
#: with: where a bead is, for what is emitted; beside the beads, for what passes straight through.
WELL_FILLED = 0.4


@dataclass(frozen=True)
class Assumed:
    """A setup from a report, with what its images need."""

    instrument: Instrument
    """With a sample on its stage, and a readout for each camera."""
    table: Compiled
    """Its light paths, with how much light each makes."""
    centres: Mapping[str, tuple[float, float]]
    """By sample: where on its stage the middle of what lies on it is, along x and y."""


def assume(instrument: Instrument, predictions: Predictions) -> Assumed:
    """`instrument`, whose optics do what `predictions` say, with what neither of them says.

    Only what is missing is made up: what a camera, a light path or a stage states, it keeps.
    """
    complete = replace(
        instrument,
        cubes={
            name: replace(cube, element=_complete(cube.element))
            for name, cube in instrument.cubes.items()
        },
    )
    return Assumed(
        instrument=complete,
        table=Compiled(complete, tuple(_lit(complete, one) for one in predictions.configurations)),
        centres={
            sample: (
                _reference(instrument, predictions, sample, "x"),
                _reference(instrument, predictions, sample, "y"),
            )
            for sample in instrument.samples()
        },
    )


def _complete(element: Element | None) -> Element | None:
    """`element`, with beads on it or a readout, if it is to have one and has none."""
    if isinstance(element, SampleHolder) and not element.simulations:
        return replace(element, simulation=SAMPLE, simulations={SAMPLE: BEADS})  # type: ignore[dict-item]
    if isinstance(element, Sensor) and element.readout is None:
        return replace(element, readout=READOUT)  # type: ignore[arg-type] - read from the library
    return element


def _lit(instrument: Instrument, one: Configuration) -> Configuration:
    """`one`, with as much light as fills `WELL_FILLED` of its detector's pixels."""
    if one.light is None or one.signal is not None:
        return one
    camera = instrument.cubes[one.detector]
    pixels = camera.element.axes["x"].size * camera.element.axes["y"].size
    full = instrument.cubes[one.light].element.max_power
    electrons = WELL_FILLED * camera.element.readout.full_well
    # The optics share a light of no known field evenly among the pixels (`predict.assemble`).
    per_mw_ms = electrons * pixels / (full * camera.tunes["exposure"].initial)
    return one.model_copy(update={"signal": Signal(electrons_per_mw_ms=Electrons(total=per_mw_ms))})


def _reference(instrument: Instrument, predictions: Predictions, sample: str, along: str) -> float:
    """Where `sample`'s stage has the point the design was traced with, `along` x or y."""
    return sum(
        predictions.reference.get(move.name, 0.0)
        for move in instrument.cubes[sample].moves.values()
        if move.along == along
    )
