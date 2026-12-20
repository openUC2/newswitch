"""How what was measured of a camera differs from what its design says: what to look for, in words.

Both are the same matrix, the stage micrometres of a step along a column and along a row. Turned
around, each says how the image moves with either axis of the stage, and that is compared: an axis
that moves it too far, or the other way, is one motor's; what both do alike is the camera's, or the
lenses'.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np

#: How far off is said: this share of how far the image moves, and as much to the side.
TOLERANCE = 0.05

Linear = Sequence[Sequence[float]]


@dataclass(frozen=True)
class MovedBy:
    """What moves the image along x, or along y."""

    name: str
    """The variable: ``stage.x``."""
    steps_per_um: float | None = None
    """What its motor is said to take; None: nobody says."""


def _steps(axis: MovedBy, times: float) -> str:
    """What would be wrong with `axis`, were it its motor that takes it `times` as far."""
    if axis.steps_per_um is None:
        return f"{axis.name} goes {times:.2f} times as far as it says"
    return (
        f"steps_per_um of {axis.name} is {axis.steps_per_um:g} and has to be "
        f"{axis.steps_per_um / times:.4g}"
    )


def _degrees(angle: float) -> float:
    """`angle` from -180 to 180 degrees."""
    return (angle + 180.0) % 360.0 - 180.0


def off_design(measured: Linear, designed: Linear, x: MovedBy, y: MovedBy) -> list[str]:
    """How a camera's `measured` matrix differs from the `designed` one by more than `TOLERANCE`:
    nothing, where it does not."""
    # Pixels the image moves per micrometre: a column for x and one for y.
    found, meant = (
        -np.linalg.inv(np.array(one, dtype=float)[:2, :2]) for one in (measured, designed)
    )
    times = [float(np.hypot(*found[:, i]) / np.hypot(*meant[:, i])) for i in (0, 1)]
    turned = [
        _degrees(
            math.degrees(
                math.atan2(found[1, i], found[0, i]) - math.atan2(meant[1, i], meant[0, i])
            )
        )
        for i in (0, 1)
    ]
    least = math.degrees(math.asin(TOLERANCE))
    mirrored = bool(np.linalg.det(found) * np.linalg.det(meant) < 0.0)
    direction = _direction(turned, least, mirrored, x, y)
    said = [] if direction is None else [direction]

    off = [abs(one - 1.0) > TOLERANCE for one in times]
    if all(off) and abs(times[0] / times[1] - 1.0) <= TOLERANCE:
        both = math.sqrt(times[0] * times[1])
        said.append(
            f"the image moves {both:.2f} times as far as designed, along x and y: the "
            f"magnification is {both:.2f} times the design's, or {_steps(x, both)}, and "
            f"{_steps(y, both)}"
        )
    else:
        said += [
            f"{axis.name} moves the image {one:.2f} times as far as designed: {_steps(axis, one)}"
            for axis, one, is_off in zip((x, y), times, off, strict=True)
            if is_off
        ]
    return said


def _direction(
    turned: list[float], least: float, mirrored: bool, x: MovedBy, y: MovedBy
) -> str | None:
    """What the ways the image moves say, each `turned` by so many degrees against the design;
    None: they are the design's, to within `least`."""
    other_way = [abs(angle) > 180.0 - least for angle in turned]
    if all(other_way):
        return (
            f"{x.name} and {y.name} both move the image the other way: the camera is turned by 180 "
            "degrees, or both axes are inverted (the sign of steps_per_um)"
        )
    if mirrored:
        for axis, other, is_other_way, stays in (
            (x, y, other_way[0], turned[1]),
            (y, x, other_way[1], turned[0]),
        ):
            if is_other_way and abs(stays) <= least:
                return (
                    f"{axis.name} moves the image the other way, and {other.name} does not: "
                    f"{axis.name} is inverted (the sign of steps_per_um), or the image is mirrored"
                )
        return (
            f"the image is mirrored and turned against the design: {x.name} and {y.name} are "
            "swapped, one axis is inverted, or the camera is mounted another way"
        )
    if max(abs(angle) for angle in turned) <= least:
        return None
    # By the same angle along both, which may lie either side of 180 degrees.
    angle = _degrees(turned[0] + _degrees(turned[1] - turned[0]) / 2.0)
    return f"the image is turned by {angle:.1f} degrees against the design: the camera is turned"
