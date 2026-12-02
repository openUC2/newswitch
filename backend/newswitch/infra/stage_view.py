"""What the agent's stage view (``infra/ui/agent/stage.bsx``) draws beyond the camera streams.

The view is one 3D scene in the sample's micrometres, the space the acquisitions are stored in:
the stage as a plate the size of its travel, the scene mikro made of the latest acquisition, and
each camera's stream where it looks now (`newswitch.infra.streaming.lovekit.placement_steps`).
Orkestrator lines them up by their output axes: SPACE axes x, y and z, converted to meters, with
the sample's z up (``core/blok/mount/frame.ts``).

The plate is the unit plate asset (`newswitch.infra.ui.plate`) under a `Transform`: its matrix
(`plate_matrix`) scales it to the stage's travel and places it as the sample's mount says, in the
scene's meters with Y up. It sits just below the plane in focus, so what is in focus is drawn on
it.

Needs the extra ``agent`` (mikro's `Scene`).
"""

from __future__ import annotations

import asyncio
from collections.abc import Sequence
from dataclasses import dataclass, field

import numpy as np
from mikro.api.schema import Scene

from newswitch.states.space import SpaceState
from newswitch.states.values import MoveState

#: The stage plate's thickness, in micrometres: thin beside its travel, thick enough to read.
PLATE_THICKNESS_UM = 2000.0
#: How far below the plane in focus the plate's top is, in micrometres: so the images in focus
#: are drawn on it, not into it, while the focus wanders up to `FOLLOW_TOLERANCE_UM` from it.
PLATE_BELOW_UM = 50.0
#: The cube that is the stage, by the convention every agent blok follows.
STAGE = "stage"
#: How often `follow_stage` looks whether the plate moved, in seconds.
FOLLOW_INTERVAL_S = 1.0
#: How far the plate must move before the view is updated, in micrometres: the focus's readings
#: change many times a second, and the plate need not follow each.
FOLLOW_TOLERANCE_UM = 25.0

#: Sample micrometres (z up) to the scene's meters with Y up: (x, y, z) -> (x, z, -y).
TO_SCENE = np.array(
    [
        [1e-6, 0.0, 0.0, 0.0],
        [0.0, 0.0, 1e-6, 0.0],
        [0.0, -1e-6, 0.0, 0.0],
        [0.0, 0.0, 0.0, 1.0],
    ]
)


@dataclass
class StageView:
    """The stage view's own: the latest acquisition's scene, and where the stage plate is."""

    latest: Scene | None = None
    """The scene mikro made of the latest acquisition (`MikroDatasetStore.show`); None before."""
    plate: list[list[float]] = field(default_factory=list)
    """The unit plate (x and y from 0 to 1, z from -1 to 0) to the scene's meters with Y up, as
    four rows (`plate_matrix`); none while there is no stage, or no sample, to put it on."""


def plate_matrix(
    mount: Sequence[Sequence[float]],
    x_range: tuple[float, float],
    y_range: tuple[float, float],
    top_um: float,
) -> list[list[float]]:
    """The unit plate scaled to a stage's travel and placed on the sample, in the scene.

    `mount` is the sample's mount (stage micrometres to sample micrometres); `x_range` and
    `y_range` are where the stage can look, in stage micrometres; `top_um` is the sample z of the
    plate's top.
    """
    (x0, x1), (y0, y1) = x_range, y_range
    to_stage = np.array(
        [
            [x1 - x0, 0.0, 0.0, x0],
            [0.0, y1 - y0, 0.0, y0],
            [0.0, 0.0, PLATE_THICKNESS_UM, 0.0],
            [0.0, 0.0, 0.0, 1.0],
        ]
    )
    on_sample = np.asarray(mount, dtype=float) @ to_stage
    on_sample[2, 3] = top_um
    return [[float(value) for value in row] for row in TO_SCENE @ on_sample]


def stage_plate(space: SpaceState, move: MoveState) -> list[list[float]]:
    """Where the stage plate is now (`plate_matrix`): under the sample the first placed camera
    sees (else the only sample), just below the plane it is focused on. None while the stage has
    no limits along x and y, or there is no sample to put it on."""
    axes = move.moves.get(STAGE, {})
    x, y = axes.get("x"), axes.get("y")
    if x is None or y is None:
        return []
    x0, x1, y0, y1 = x.minimum, x.maximum, y.minimum, y.maximum
    if x0 is None or x1 is None or y0 is None or y1 is None:
        return []
    placed = next((found for found in space.detectors.values() if found.sample), None)
    sample = placed.sample if placed is not None else None
    if sample is None and len(space.samples) == 1:
        sample = next(iter(space.samples))
    if sample is None or sample not in space.samples:
        return []
    focus = float(placed.to_sample[2][3]) if placed is not None else 0.0
    return plate_matrix(
        space.samples[sample].mount,
        (float(x0), float(x1)),
        (float(y0), float(y1)),
        focus - PLATE_BELOW_UM,
    )


def plate_moved(before: list[list[float]], after: list[list[float]]) -> bool:
    """Whether the plate moved by more than `FOLLOW_TOLERANCE_UM` (or appeared or went)."""
    if not before or not after:
        return before != after
    # The scene's meters; any entry, offset or scale, by as much as the tolerance.
    return bool(np.abs(np.array(after) - np.array(before)).max() > FOLLOW_TOLERANCE_UM * 1e-6)


async def follow_stage(space: SpaceState, move: MoveState, view: StageView) -> None:
    """Background: keep the stage plate where `stage_plate` says, as the stage and the focus
    move and samples are mounted: looked at every `FOLLOW_INTERVAL_S`, updated once it moved by
    more than `FOLLOW_TOLERANCE_UM`."""
    while True:
        plate = stage_plate(space, move)
        if plate_moved(view.plate, plate):
            view.plate = plate
        await asyncio.sleep(FOLLOW_INTERVAL_S)
