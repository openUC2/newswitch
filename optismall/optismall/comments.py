"""``predictions.yml`` as it is read: what every part of it means, and each light path in words.

Generated with the file, from the same numbers, so that what it says is never of another design.
newswitch reads past all of it.
"""

from __future__ import annotations

import math
import re
from collections.abc import Iterator

from newswitch.instrument.predict import Configuration
from newswitch.instrument.predictions import Predictions
from newswitch.instrument.spec import Instrument

_HEADER = """\
# What the optics of {name} do, as optismall traced them: newswitch answers from this, and traces
# nothing. Generated, comments included, and never edited: run `just predict {folder}` at the
# repository's root after changing microscope.yml, and commit both.
#
# This is the design, not this copy of it: where calibrate_light_path has measured a detector's
# pixels, newswitch uses what it measured instead of pixel_to_stage.
"""

#: What a key means, by how far it is indented and its name.
_KEYS = {
    (0, "design"): "of microscope.yml as it was traced: newswitch refuses this file for another",
    (0, "detectors"): "each with every light path that ends on it",
    (4, "matrix_depends_on"): "a calibration of its pixels holds for one setting of these",
    (4, "changes"): "what changing each variable changes in its image",
    (4, "configurations"): "one per light and setting of the slots, traced at its band_nm",
    (8, "slots"): "what every swap is set to",
    (8, "sample"): "what it sees, and whose stage the matrix is of",
    (8, "band_nm"): "the mean wavelength arriving",
    (8, "pixel_to_stage"): "um on the stage: [per pixel x, per pixel y, offset], from pixel 0, "
    "unbinned, everything where it starts",
    (8, "axes"): "where each takes the view, in um per um it moves: [x, y, optical axis]",
    (8, "pixel_to_stage_per_um"): "what each adds to the matrix per um it moves: "
    "[per pixel x, per pixel y]",
    (8, "focus"): "blur is rms, on the sensor: in focus, and per um out of it [away from the lens, "
    "nearer]",
    (8, "corner"): "at the corner of the sensor: light against its middle, and distortion",
}
#: The same, where it depends on what the key says.
_VALUES = {
    (8, "light", "null"): "no light makes a channel here",
    (8, "slots", "{}"): "nothing here swaps",
    (8, "kind", "emitted"): "a dye emits it",
    (8, "kind", "direct"): "the light itself, through the sample or sent back by it",
}
_SIGNAL = {
    "emitted": "on a reference sample: a dye that emits all it takes up",
    "direct": "on a reference sample: one that takes nothing of the light",
}

#: What the words of ``changes`` mean.
_CHANGES = {
    "position": "where it looks",
    "scale": "how large a pixel is on the sample, or how the image is turned",
    "blur": "how sharp it is",
    "colour": "the mean wavelength arriving",
    "light": "how much light arrives",
    "pixels": "how many pixels the image has",
    "sample": "which sample it sees, or whether it sees any",
}

_KEY = re.compile(r"^(?P<indent> *(?:- )?)(?P<key>[^\s:]+):(?: (?P<value>.*))?$")


def _turned(one: Configuration) -> str:
    """How the image lies against the stage's x and y."""
    (xx, xy), (yx, yy) = one.linear
    turn = math.degrees(math.atan2(yx, xx))
    if xx * yy - xy * yx < 0.0:  # mirrored, and then turned
        turn = math.degrees(math.atan2(-yx, -xx)) if xx < 0.0 else turn
        mirrored = "mirrored along x" if xx < 0.0 else "mirrored along y"
        return mirrored if abs(turn) < 0.01 else f"{mirrored} and turned by {turn:.3g}°"
    return "upright" if abs(turn) < 0.01 else f"turned by {abs(turn):.3g}°"


def _way(instrument: Instrument, one: Configuration) -> str:
    """The cubes its light goes through, from the source to the detector."""
    state = {**instrument.initial_state(), **one.slots}
    cubes = [one.sample]
    if one.light is not None:
        routes = instrument.routes(instrument.illumination, one.light, one.sample)
        cubes = [edge.source for edge in routes[0]] + cubes if routes else cubes
    seen = instrument.detection_routes(one.detector, state)
    return " -> ".join([*cubes, *(edge.target for edge in seen[0])])


def _held(instrument: Instrument, swap: str, slot: int) -> str:
    """What `swap` has in `slot`: its name, or what kind of thing it is."""
    element = instrument.variables[swap].slots[slot]
    return getattr(element, "name", None) or element.kind


def _in_words(instrument: Instrument, one: Configuration) -> list[str]:
    """A light path in two lines: where the light goes, and what the detector sees by it."""
    *_, axis_y, axis_x = instrument.detector_axes(one.detector)
    (xx, xy), (yx, yy) = one.linear
    across, down = math.hypot(xx, yx), math.hypot(xy, yy)
    scale = f"{across:.4g} um per pixel"
    if instrument.scanner_of(one.detector) is None:
        scale = f"{axis_x.step / across:.4g}x, {scale}"
    set_to = ", ".join(
        f"{name} {slot}: {_held(instrument, name, slot)}" for name, slot in one.slots.items()
    )
    return [
        _way(instrument, one) + (f" (with {set_to})" if set_to else ""),
        f"{scale}, {across * axis_x.size:.4g} x {down * axis_y.size:.4g} um in view, sharp over "
        f"{one.focus.depth_of_field_um:.3g} um; the image is {_turned(one)} against the stage",
    ]


def _annotated(instrument: Instrument, predictions: Predictions) -> Iterator[str]:
    """Each line of the file, with what is said before and behind it."""
    paths = iter(
        [
            one
            for detector in predictions.to_data()["detectors"]
            for one in predictions.configurations
            if one.detector == detector
        ]
    )
    section, kind = "", ""
    for line in predictions.dump().splitlines():
        found = _KEY.match(line)
        if found is None:
            yield line
            continue
        at, key, value = len(found["indent"]), found["key"], found["value"] or ""
        if at == 4:
            section = key
        if "- " in found["indent"] and at == 8:
            for said in _in_words(instrument, next(paths)):
                yield f"      # {said}"
        if (at, key) == (8, "kind"):
            kind = value
        said = _VALUES.get((at, key, value)) or _KEYS.get((at, key))
        if (at, key) == (8, "signal"):
            said = _SIGNAL[kind]
        if at == 6 and section == "changes":
            said = f"while it looks at the sample on {key}"
        if said and value.startswith("{") and value != "{}":  # long already: said above it
            yield f"{' ' * at}# {said}"
            yield line
        else:
            yield f"{line}  # {said}" if said else line
        if (at, key) == (4, "changes"):
            yield from (f"      # {word}: {meaning}" for word, meaning in _CHANGES.items())


def commented(instrument: Instrument, predictions: Predictions) -> str:
    """`predictions` of `instrument` as its file holds them, said in words as well."""
    header = _HEADER.format(name=instrument.name, folder=instrument.folder.name)
    return header + "\n".join(_annotated(instrument, predictions)) + "\n"
