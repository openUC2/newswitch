"""Measuring where on its axis each motor of the stage counts from.

The design counts an axis from its own zero, somewhere in the middle of its travel; a motor counts
from where it was homed, its endstop. How far that is apart differs from one copy of a microscope
to the next, and nothing but looking tells: the design says where the stage is with its sample's
reference point in the middle of the image and in focus (`Predictions.reference`), so with the point
brought there, that is where the stage is, whatever its motors count.

Until then the end of the travel an axis homes to is taken to be its motor's 0
(`newswitch.instrument.from_report`). What is measured is used at once, and kept in the calibration
store.
"""

from __future__ import annotations

import logging
from collections.abc import Iterator

from arkitekt import Task

from newswitch.calibration.models import CalibratedAxis
from newswitch.calibration.states import CalibrationState
from newswitch.managers import protocols
from newswitch.managers.services.space import SpaceManager
from newswitch.managers.services.values import Values
from newswitch.routines.common import first_camera

logger = logging.getLogger(__name__)

#: How far an axis may turn out to be shifted, as a share of its travel: more is another mistake.
MOST_OF_TRAVEL = 0.5


def _problems(values: Values, wanted: dict[str, float]) -> Iterator[str]:
    """Why the moves cannot be taken to be where `wanted` says they are."""
    unhomed = [name for name in wanted if name not in values.homed]
    if unhomed:
        yield (
            f"home the stage first: {', '.join(unhomed)} was not homed since the start, so its "
            "motor counts from anywhere"
        )
        return
    for name, there in wanted.items():
        variable = values.instrument.variables[name]
        low, high = variable.min, variable.max
        if low is None or high is None:
            continue
        if not low <= there <= high:
            yield (
                f"{name}: the design has the reference point at {there:.1f} um, and its axis only "
                f"from {low:g} to {high:g} um: one of both is wrong"
            )
            continue
        shift = there - values[name]
        if abs(shift) > MOST_OF_TRAVEL * (high - low):
            yield (
                f"{name} would be shifted by {shift:.0f} um, more than half its travel: it is not "
                "the reference point that is in the middle of the image, the axis homes to its "
                "other end, or it is inverted (the sign of steps_per_um)"
            )


def calibrate_axes(
    optics_manager: protocols.OpticsManager,
    calibration_manager: protocols.CalibrationManager,
    calibration_state: CalibrationState,
    space: SpaceManager,
    values: Values,
    detector_manager: protocols.DetectorManager,
    task: Task,
    detector_name: str | None = None,
    moves: list[str] | None = None,
) -> list[CalibratedAxis]:
    """Calibrate where the stage's axes count from: its endstops against the design's zero.

    First home the stage, bring the sample's reference point (the one the design is traced with:
    `just check-setup` names it) into the middle of the image, and focus it. Then call this: the
    design says where the stage is now. Nothing moves; where everything is has other numbers from
    then on, and an axis goes as far as both its design and its motor do.

    Args:
        detector_name: The camera whose image the point is in the middle of; by default, the first
            that is on.
        moves: Which moves to calibrate (``stage.x``); by default, all that the design says.

    Returns:
        Where each motor counts from.

    Raises:
        ValueError: The stage was not homed, or cannot be where the design has it. Then nothing
            changed.
    """
    name = detector_name or first_camera(detector_manager, values)
    designed = optics_manager.reference(name)
    if not designed:
        raise ValueError(
            f"{values.instrument.name}: nothing says where its design has the stage (only an "
            "optikit report does), so its moves count as their motors do"
        )
    unknown = sorted(set(moves or ()) - set(designed))
    if unknown:
        raise ValueError(f"The design says nothing of {unknown}, only of {sorted(designed)}")
    wanted = {move: at for move, at in designed.items() if moves is None or move in moves}
    counters = {move: values.counter(move) for move in wanted}
    problems = list(_problems(values, wanted))
    if problems:
        raise ValueError("; ".join(problems))

    before = values.roles.looks_at(name, values.snapshot())
    for index, (move, there) in enumerate(wanted.items()):
        task.progress(int(100 * index / len(wanted)), f"{move} is at {there:.1f} um")
        further = values.set_zero(move, counters[move].zero_um + there - values[move])
        optics_manager.zero_moved(move, further)
    after = values.roles.looks_at(name, values.snapshot())
    x, y, z = (now - then for now, then in zip(after, before, strict=True))
    space.counted_anew(space.sample_of(name), (x, y, z))
    calibration_manager.set_axes(
        {move: (counter.zero_um, counter.stated_zero_um) for move, counter in counters.items()}
    )
    found = [one for one in calibration_state.axes if one.move in wanted]
    for one in found:
        logger.info(
            "%s: its motor counts from %.1f um, %.1f um from where the design takes it to",
            one.move,
            one.zero_um,
            one.shift_um,
        )
    task.progress(100, f"{', '.join(wanted)} calibrated")
    return found
