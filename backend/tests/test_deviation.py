"""What is said of a camera that does not see as its design has it (`instrument.deviation`)."""

from __future__ import annotations

import math

import numpy as np
import pytest

from newswitch.instrument.deviation import MovedBy, off_design

#: What the design has: 0.12 um per pixel, the image mirrored along x.
DESIGNED = [[-0.12, 0.0], [0.0, 0.12]]
X, Y = MovedBy("stage.x", -8.0), MovedBy("stage.y", -8.0)


def seen(x_times: float = 1.0, y_times: float = 1.0, turned: float = 0.0) -> np.ndarray:
    """What is measured where the image moves that many times as far with x and with y as designed
    (a negative one: the other way), and the camera is turned."""
    follows = -np.linalg.inv(np.array(DESIGNED)) @ np.diag([x_times, y_times])
    turn = math.radians(turned)
    camera = np.array([[math.cos(turn), -math.sin(turn)], [math.sin(turn), math.cos(turn)]])
    return -np.linalg.inv(camera @ follows)


def test_what_is_as_designed_is_not_mentioned() -> None:
    """To within 5 %, and as much to the side."""
    for measured in (seen(), seen(1.04, 0.97), seen(turned=2.5), seen(1.03, 1.03, -2.0)):
        assert off_design(measured.tolist(), DESIGNED, X, Y) == []


@pytest.mark.parametrize(
    ("measured", "says"),
    [
        (seen(2.5, 2.5), ["2.50 times as far as designed, along x and y"]),
        (seen(2.5, 2.5), ["steps_per_um of stage.y is -8 and has to be -3.2"]),
        (seen(1.06), ["stage.x moves the image 1.06 times as far"]),
        (seen(1.0, 0.5), ["steps_per_um of stage.y is -8 and has to be -16"]),
        (seen(-1.0), ["stage.x is inverted"]),
        (seen(1.0, -1.0), ["stage.y is inverted"]),
        (seen(-2.0), ["stage.x is inverted", "stage.x moves the image 2.00 times as far"]),
        (seen(-1.0, -1.0), ["the camera is turned by 180 degrees, or both axes are inverted"]),
        (seen(turned=4.0), ["turned by 4.0 degrees"]),
        (seen(turned=-90.0), ["turned by -90.0 degrees"]),
        (seen(-1.0, turned=90.0), ["mirrored and turned"]),
    ],
)
def test_what_is_off_is_said_with_what_to_look_for(measured: np.ndarray, says: list[str]) -> None:
    """One sentence for what is wrong with the directions, one for how far."""
    found = off_design(measured.tolist(), DESIGNED, X, Y)
    assert len(found) == len(says), found
    for sentence, what in zip(found, says, strict=True):
        assert what in sentence


def test_without_steps_it_says_how_far_the_axis_goes() -> None:
    """Where nothing states a motor's steps, there is no number to correct."""
    (said,) = off_design(seen(2.0).tolist(), DESIGNED, MovedBy("x"), MovedBy("y"))
    assert "x goes 2.00 times as far as it says" in said
