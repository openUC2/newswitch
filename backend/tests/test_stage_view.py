"""The agent's stage view: the stage plate where the stage can look, and the plate asset."""

import json
import struct

import numpy as np
import pytest

pytest.importorskip("mikro")

from newswitch.infra.stage_view import (
    FOLLOW_TOLERANCE_UM,
    PLATE_BELOW_UM,
    PLATE_THICKNESS_UM,
    StageView,
    plate_matrix,
    plate_moved,
    stage_plate,
)
from newswitch.infra.ui.plate import PLATE_FILE, plate_glb
from newswitch.models.space import DetectorPlacement, SampleSpace
from newswitch.models.values import MoveValue
from newswitch.states.space import SpaceState
from newswitch.states.values import MoveState

#: A sample mounted 1 mm along x and 2 mm along y from its stage's origin.
MOUNT = [
    [1.0, 0.0, 0.0, 1000.0],
    [0.0, 1.0, 0.0, 2000.0],
    [0.0, 0.0, 1.0, 0.0],
    [0.0, 0.0, 0.0, 1.0],
]


def scene(point_um: tuple[float, float, float]) -> list[float]:
    """Sample micrometres, z up, as the scene's meters with Y up: (x, z, -y)."""
    x, y, z = point_um
    return [x * 1e-6, z * 1e-6, -y * 1e-6]


def on_plate(matrix: list[list[float]], u: float, v: float, w: float) -> np.ndarray:
    """Where the unit plate's point (u, v, w) is in the scene."""
    return (np.array(matrix) @ np.array([u, v, w, 1.0]))[:3]


def test_the_plate_covers_the_travel_on_the_sample_just_below_the_focus() -> None:
    """The plate's top corners are the travel's corners, moved as the mount says; its top is at
    the height asked, and it is as thick as a plate."""
    matrix = plate_matrix(MOUNT, (0.0, 100_000.0), (-20_000.0, 40_000.0), top_um=5.0)
    assert on_plate(matrix, 0, 0, 0) == pytest.approx(scene((1000.0, -18_000.0, 5.0)))
    assert on_plate(matrix, 1, 1, 0) == pytest.approx(scene((101_000.0, 42_000.0, 5.0)))
    assert on_plate(matrix, 0, 0, -1) == pytest.approx(
        scene((1000.0, -18_000.0, 5.0 - PLATE_THICKNESS_UM))
    )


def moves(**limits: tuple[float, float] | None) -> MoveState:
    """The stage's x, y and z, with these limits (left out or None: an axis without)."""
    axes = {}
    for name in ("x", "y", "z"):
        lo, hi = limits.get(name) or (None, None)
        axes[name] = MoveValue(
            name=f"stage.{name}", current=0.0, unit="um", along=name, minimum=lo, maximum=hi
        )
    return MoveState(moves={"stage": axes})


def test_the_stage_plate_is_under_the_sample_a_camera_sees() -> None:
    """The mount of the sample the camera sees, the stage's limits, the plane in focus."""
    space = SpaceState(
        samples={"sample": SampleSpace(sample="sample", mount=MOUNT)},
        detectors={
            "camera": DetectorPlacement(
                detector="camera",
                to_sample=[[1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 1, 30.0], [0, 0, 0, 1]],
                sample="sample",
            )
        },
    )
    plate = stage_plate(space, moves(x=(0.0, 100_000.0), y=(0.0, 60_000.0)))
    assert plate == plate_matrix(MOUNT, (0.0, 100_000.0), (0.0, 60_000.0), 30.0 - PLATE_BELOW_UM)


def test_without_limits_or_a_sample_there_is_no_plate() -> None:
    """No plate without the stage's x and y limits or a sample to put it under."""
    sample = SpaceState(samples={"sample": SampleSpace(sample="sample", mount=MOUNT)})
    assert stage_plate(sample, moves(x=(0.0, 1.0), y=None)) == []
    assert stage_plate(SpaceState(), moves(x=(0.0, 1.0), y=(0.0, 1.0))) == []
    assert stage_plate(sample, MoveState()) == []
    # One sample and no camera on it: that sample's, at height 0.
    assert stage_plate(sample, moves(x=(0.0, 1.0), y=(0.0, 1.0))) == plate_matrix(
        MOUNT, (0.0, 1.0), (0.0, 1.0), -PLATE_BELOW_UM
    )


def test_the_plate_follows_the_focus_only_once_it_moved_far_enough() -> None:
    """The focus's readings change all the time: the plate moves once they are off by more than
    the tolerance, and when it appears or goes."""
    travel = ((0.0, 100_000.0), (0.0, 60_000.0))
    here = plate_matrix(MOUNT, *travel, top_um=0.0)
    assert not plate_moved(here, plate_matrix(MOUNT, *travel, top_um=FOLLOW_TOLERANCE_UM * 0.9))
    assert plate_moved(here, plate_matrix(MOUNT, *travel, top_um=FOLLOW_TOLERANCE_UM * 1.1))
    assert plate_moved([], here) and plate_moved(here, [])
    assert not plate_moved([], [])


def test_a_view_starts_with_nothing_to_overlay() -> None:
    """Before an acquisition and the first look at the stage, there is nothing to draw."""
    view = StageView()
    assert view.latest is None and view.plate == []


def test_the_shipped_plate_is_the_one_written_here() -> None:
    """The asset is what `plate_glb` writes (``python -m newswitch.infra.ui.plate`` again if not):
    a GLB of one mesh spanning the unit plate."""
    data = PLATE_FILE.read_bytes()
    assert data == plate_glb()
    magic, version, length = struct.unpack_from("<4sII", data, 0)
    assert (magic, version, length) == (b"glTF", 2, len(data))
    size, kind = struct.unpack_from("<I4s", data, 12)
    assert kind == b"JSON"
    gltf = json.loads(data[20 : 20 + size])
    position = gltf["accessors"][gltf["meshes"][0]["primitives"][0]["attributes"]["POSITION"]]
    assert (position["min"], position["max"]) == ([0.0, 0.0, -1.0], [1.0, 1.0, 0.0])
