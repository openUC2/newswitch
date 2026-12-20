"""Calibrating a microscope made from an optikit report: where its motors count from, where its
light paths are in focus, and what is said where it is not built as designed.

The rig is the committed setup with its real drivers on a virtual board, and a camera that sees
beads where the motors really are (`Rig`): how many steps a motor takes per micrometre, and where
its endstop is, are the rig's own, whatever the setup says.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterator
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest
import yaml
from koil import Koil
from optismall.twin.parts import twin_parts
from optismall.twin.uc2_bus import VirtualUC2Bus, VirtualUC2BusConfig
from scipy import ndimage

from newswitch import general_config
from newswitch.calibration.axes import calibrate_axes
from newswitch.calibration.light_path import calibrate_light_path
from newswitch.calibration.models import CalibratedAxis
from newswitch.instrument import spec
from newswitch.instrument.devices import load
from newswitch.instrument.spec import Instrument
from newswitch.managers.drivers.uc2.dispatch import apply_uc2_event
from newswitch.managers.protocols.uc2 import UC2BusManager
from newswitch.microscope import parts
from newswitch.microscope.parts import Microscope, Parts, build_microscope, bus_config
from newswitch.models.space import Position
from newswitch.models.uc2 import PositionUpdate
from newswitch.reference import REFERENCE_INSTRUMENT
from newswitch.routines.autofocus import run_autofocus
from newswitch.states.uc2 import UC2State
from tests.conftest import SMALL_CAMERA, Change, edited, run_settings, small_camera

#: The design's: where the stage has the reference point in view, and in focus.
REFERENCE = {"stage.x": -8000.0, "stage.y": 0.0, "stage.z": 5063.46}
#: Micrometres of the stage a step of one pixel is, by the report's Jacobian.
UM_PER_PIXEL = 1.0 / 8.2544


class _Task:
    """What a routine reports to."""

    def __init__(self) -> None:
        self.said: list[str] = []

    def progress(self, percent: int, message: str = "") -> None:
        """Keep what is said."""
        self.said.append(message)

    def pausepoint(self) -> None:
        """Never paused."""


class _Bus(VirtualUC2Bus):
    """A board whose motors are there at once."""

    async def amove_axis(
        self,
        axis: str,
        target: float,
        is_absolute: bool = False,
        speed: float | None = None,
        acceleration: float | None = None,
    ) -> float:
        """As the virtual one, at no speed to wait for."""
        return await super().amove_axis(axis, target, is_absolute, speed=1e9)


def _small_and_free(data: dict[str, Any]) -> None:
    """A camera of `SMALL_CAMERA`, and a stage that may move: z as far as the design needs it."""
    data["overrides"]["camera"]["manufacturer"] = "Simulated"
    data["additions"]["camera"]["vendor_options"] = {
        "sensor_width": SMALL_CAMERA[0],
        "sensor_height": SMALL_CAMERA[1],
        "frame_rate": 163.0,
    }
    data["allow_motion"] = True
    data["overrides"]["frame-xyz/z"]["pos"] = {"max": 6000.0}


class Rig:
    """A microscope as built: `zeros` are where its endstops are, by the design's count, and
    `takes` how many steps its motors really take per micrometre."""

    def __init__(
        self,
        folder: Path,
        tmp_path: Path,
        takes: dict[str, float] | None = None,
        zeros: dict[str, float] | None = None,
    ) -> None:
        """Started: `folder` as it is now, calibrated as ``tmp_path/calibration`` says."""
        self.takes = {"X": -3.2, "Y": -3.2, "Z": 3.2} | (takes or {})
        self.zeros = {"X": -9870.0, "Y": -10050.0, "Z": 6040.0} | (zeros or {})
        devices = load(folder)
        self.built = build_microscope(
            run_settings(tmp_path, instrument=folder),
            devices.instrument,
            Parts(bus=self._bus),
            devices.predictions,
        )
        self.built.detector.capture_image = self.capture_image  # type: ignore[method-assign]
        rng = np.random.default_rng(1)
        beads = np.zeros((1400, 1400))
        beads[rng.integers(0, 1400, 2000), rng.integers(0, 1400, 2000)] = 1.0
        self.beads = ndimage.gaussian_filter(beads, 2.0, mode="wrap")
        self.task = _Task()

    def _bus(self, instrument: Instrument, state: UC2State) -> UC2BusManager:
        config = bus_config(instrument.hardware)
        self.stated = {
            "X": config.steps_per_um_x,
            "Y": config.steps_per_um_y,
            "Z": config.steps_per_um_z,
        }
        self.bus = _Bus(state=state, config=VirtualUC2BusConfig.from_board(config))
        return self.bus

    def where(self, axis: str) -> float:
        """Where an axis really is, by the design's count."""
        steps = self.bus._positions[axis] * self.stated[axis]
        return self.zeros[axis] + steps / self.takes[axis]

    def capture_image(self, name: str | None = None) -> SimpleNamespace:
        """The beads where the stage is: as the design has it (columns along -x, rows along y)."""
        columns, rows = np.meshgrid(
            np.arange(SMALL_CAMERA[0]) - (SMALL_CAMERA[0] - 1) / 2.0,
            np.arange(SMALL_CAMERA[1]) - (SMALL_CAMERA[1] - 1) / 2.0,
        )
        x = self.where("X") / UM_PER_PIXEL - columns
        y = self.where("Y") / UM_PER_PIXEL + rows
        image = ndimage.map_coordinates(self.beads, [y, x], order=1, mode="grid-wrap")
        out_of_focus = abs(self.where("Z") - REFERENCE["stage.z"])
        return SimpleNamespace(data=ndimage.gaussian_filter(image * 1e5, out_of_focus / 2.0))

    def home(self) -> None:
        """Home the stage, as `home_stage` does."""
        self.built.values.home(self.built.values.moves_of("stage"))

    def bring(self, **there: float) -> None:
        """Someone takes the stage there (by the design's count), looking at the image: however far
        the motors have to be told to go for it."""
        for axis, um in there.items():
            counted = (um - self.zeros[axis]) * self.takes[axis] / self.stated[axis]
            self.bus._positions[axis] = counted
            at = PositionUpdate(axis=axis, position=counted)
            apply_uc2_event(at, self.built.values, self.built.uc2_state)

    def look_at_the_reference_point(self) -> None:
        """Into the middle of the image, and in focus."""
        self.bring(X=-8000.0, Y=0.0, Z=REFERENCE["stage.z"])

    def calibrate_axes(self, moves: list[str] | None = None) -> list[CalibratedAxis]:
        """The action, on what this is built of."""
        m = self.built
        return calibrate_axes(
            m.optics,
            m.calibration,
            m.calibration_state,
            m.space,
            m.values,
            m.detector,
            self.task,  # type: ignore[arg-type]
            moves=moves,
        )

    def calibrate_light_path(self) -> list[str]:
        """The action, on a sample in focus; what is off its design then, as published."""
        self.home()
        self.look_at_the_reference_point()
        _calibrated(self.built)
        return list(self.built.optics_state.detectors["camera"].off_design)


def _calibrated(m: Microscope) -> None:
    calibrate_light_path(
        m.optics, m.metadata, m.calibration, m.values, m.detector, m.detector_state
    )


@pytest.fixture
def start(setup_folder: Path, tmp_path: Path) -> Iterator[Callable[..., Rig]]:
    """Start the rig, again as often as it is called; its calibrations stay. `change` is what else
    its ``setup.yaml`` says."""
    pytest.importorskip("uc2_cam_py")
    edited(setup_folder, _small_and_free, small_camera)
    started: list[Rig] = []

    def starting(change: Change | None = None, **rig: Any) -> Rig:  # noqa: ANN401
        if change is not None:
            edited(setup_folder, change)
        started.append(Rig(setup_folder, tmp_path, **rig))
        return started[-1]

    with Koil():
        yield starting
        for rig in started:
            rig.built.detector.close()


# --- where the motors count from


def test_until_measured_a_motor_counts_from_the_end_it_homes_to(
    start: Callable[..., Rig], caplog: pytest.LogCaptureFixture
) -> None:
    """X and Y home to their lower end, Z to its upper one, and backs off 10000 steps of 3.2 per
    um. That nobody measured it is said at the start."""
    with caplog.at_level(logging.WARNING):
        rig = start()
    assert "stage.x, stage.y count from is not measured (calibrate_axes)" in caplog.text
    rig.home()
    values = rig.built.values
    assert (values["stage.x"], values["stage.y"]) == (-10000.0, -10000.0)
    assert values["stage.z"] == pytest.approx(6000.0 - 3125.0)
    values.set({"stage.x": -8000.0})
    assert rig.bus._positions["X"] == pytest.approx(2000.0)


def test_the_reference_point_in_view_says_where_the_motors_count_from(
    start: Callable[..., Rig],
) -> None:
    """The endstops are 130, -50 and 40 um beside where they were taken to be."""
    rig = start()
    rig.home()
    rig.look_at_the_reference_point()
    values = rig.built.values
    assert values["stage.x"] == pytest.approx(-8130.0)

    found = {one.move: one for one in rig.calibrate_axes()}
    assert {name: one.zero_um for name, one in found.items()} == pytest.approx(
        {"stage.x": -9870.0, "stage.y": -10050.0, "stage.z": 6040.0}, abs=0.01
    )
    assert found["stage.x"].shift_um == pytest.approx(130.0, abs=0.01)
    assert {name: values[name] for name in REFERENCE} == pytest.approx(REFERENCE, abs=0.01)
    # From now on the stage goes where it is told to.
    values.set({"stage.x": -5000.0, "stage.y": 300.0})
    assert (rig.where("X"), rig.where("Y")) == pytest.approx((-5000.0, 300.0), abs=0.01)


def test_an_axis_ends_where_its_design_or_its_motor_does(start: Callable[..., Rig]) -> None:
    """An endstop further in is where the axis ends; one further out gives it no more travel, and
    takes it from the other end."""
    rig = start()
    rig.home()
    rig.look_at_the_reference_point()
    rig.calibrate_axes()
    moves = rig.built.move_state.moves["stage"]
    assert (moves["x"].minimum, moves["x"].maximum) == pytest.approx((-9870.0, 10000.0), abs=0.01)
    assert (moves["y"].minimum, moves["y"].maximum) == pytest.approx((-10000.0, 9950.0), abs=0.01)
    rig.built.values.set({"stage.x": -20000.0})
    assert rig.bus._positions["X"] == pytest.approx(0.0, abs=0.01)
    with pytest.raises(ValueError, match="goes from -10000"):
        rig.built.values.check({"stage.y": 9990.0})


def test_it_is_kept_and_holds_after_the_next_start(
    start: Callable[..., Rig], tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """In the calibration store, beside what was measured of the light paths."""
    rig = start()
    rig.home()
    rig.look_at_the_reference_point()
    rig.calibrate_axes()
    (file,) = (tmp_path / "calibration").glob("*.yml")
    kept = yaml.safe_load(file.read_text(encoding="utf-8"))
    assert {one["move"] for one in kept["axes"]} == set(REFERENCE)

    caplog.clear()
    with caplog.at_level(logging.WARNING):
        again = start()
    assert "calibrate_axes" not in caplog.text
    again.home()
    assert again.built.values["stage.x"] == pytest.approx(-9870.0, abs=0.01)
    again.built.values.set({"stage.x": -8000.0})
    assert again.where("X") == pytest.approx(-8000.0, abs=0.01)


def test_calibrating_again_says_how_far_it_is_from_the_design(start: Callable[..., Rig]) -> None:
    """Not from what was measured before: that is gone."""
    rig = start()
    rig.home()
    rig.look_at_the_reference_point()
    rig.calibrate_axes()
    rig.built.values.set({"stage.x": -7990.0})
    (found,) = rig.calibrate_axes(moves=["stage.x"])
    assert (found.zero_um, found.shift_um) == pytest.approx((-9880.0, 120.0), abs=0.01)
    assert len(rig.built.calibration_state.axes) == 3


def test_the_sample_stays_where_it_is(start: Callable[..., Rig]) -> None:
    """Nothing moved, so a place on the sample is the same place, and so is an image of it."""
    rig = start()
    rig.home()
    rig.look_at_the_reference_point()
    space = rig.built.space
    before = space.looking_at("camera")
    space.remember("taken", space.placement("camera"))
    rig.calibrate_axes()
    assert space.looking_at("camera") == pytest.approx(before, abs=0.01)
    middle = {"x": (SMALL_CAMERA[0] - 1) / 2.0, "y": (SMALL_CAMERA[1] - 1) / 2.0, "z": 0.0}
    there = space.targets(Position("image:taken", middle), "camera")
    assert (there["stage.x"], there["stage.y"]) == pytest.approx((-8000.0, 0.0), abs=0.01)


# --- what is refused, and changes nothing


def _refused(rig: Rig, finding: str, moves: list[str] | None = None) -> None:
    before = {name: rig.built.values[name] for name in REFERENCE}
    with pytest.raises(ValueError, match=finding):
        rig.calibrate_axes(moves)
    assert {name: rig.built.values[name] for name in REFERENCE} == before
    assert rig.built.calibration_state.axes == []


def test_a_stage_that_was_not_homed_is_refused(start: Callable[..., Rig]) -> None:
    """Its motors count from wherever they were switched on."""
    _refused(start(), "home the stage first: stage.x, stage.y, stage.z")


def test_more_than_half_the_travel_is_another_mistake(start: Callable[..., Rig]) -> None:
    """Something else in view, or an axis that goes the other way."""
    rig = start()
    rig.home()
    rig.look_at_the_reference_point()
    rig.built.values.set({"stage.x": 5000.0})
    _refused(rig, r"stage\.x would be shifted by -13000 um, more than half its travel")


def test_a_design_that_stands_outside_its_travel_is_refused(start: Callable[..., Rig]) -> None:
    """As the committed report has it: z in focus at 5063.5 um, on an axis that ends at 5000. The
    other axes can be calibrated without it."""

    def as_committed(data: dict[str, Any]) -> None:
        del data["overrides"]["frame-xyz/z"]["pos"]
        data["allow_motion"] = False

    rig = start(as_committed)
    rig.bus.config.allow_motion = True
    rig.home()
    rig.built.values.set({"stage.x": -8100.0, "stage.y": 20.0})
    _refused(rig, r"stage\.z: the design has the reference point at 5063\.5 um")
    assert {one.move for one in rig.calibrate_axes(["stage.x", "stage.y"])} == {
        "stage.x",
        "stage.y",
    }


def test_a_move_the_design_says_nothing_of_is_refused(start: Callable[..., Rig]) -> None:
    """By its name."""
    rig = start()
    rig.home()
    _refused(rig, r"nothing of \['objective\.slot'\]", ["objective.slot"])


def test_a_description_written_by_hand_has_nothing_to_measure_against(
    microscope: Microscope,
) -> None:
    """Its moves count as their motors do."""
    with pytest.raises(ValueError, match="only an optikit report does"):
        calibrate_axes(
            microscope.optics,
            microscope.calibration,
            microscope.calibration_state,
            microscope.space,
            microscope.values,
            microscope.detector,
            _Task(),  # type: ignore[arg-type]
        )


def test_moving_before_homing_is_said_once(
    start: Callable[..., Rig], caplog: pytest.LogCaptureFixture
) -> None:
    """Its limits are of the axis, and where on it the motor is, nobody knows yet."""
    rig = start()
    with caplog.at_level(logging.WARNING):
        for x in (-7990.0, -7980.0):
            rig.built.values.set({"stage.x": x})
        assert caplog.text.count("stage.x moves without having been homed") == 1
        caplog.clear()
        rig.home()
        rig.built.values.set({"stage.y": 10.0})
    assert "without having been homed" not in caplog.text


def test_a_stage_that_was_not_homed_is_published_until_it_is(start: Callable[..., Rig]) -> None:
    """For the frontend to warn of: each move as long as its motor counts from nowhere."""
    rig = start()
    published = rig.built.move_state
    assert list(published.not_homed) == ["stage.x", "stage.y", "stage.z"]
    rig.built.values.home(["stage.z"])
    assert list(published.not_homed) == ["stage.x", "stage.y"]
    rig.home()
    assert list(published.not_homed) == []


def test_the_frontend_is_not_told_where_that_is_turned_off(
    start: Callable[..., Rig], monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """``not_homed_warning_in_frontend`` of the general configuration; the log warns all the same."""
    config = general_config.load_general_config()
    off = config.model_copy(update={"not_homed_warning_in_frontend": False})
    monkeypatch.setattr(parts, "load_general_config", lambda: off)
    rig = start()
    with caplog.at_level(logging.WARNING):
        rig.built.values.set({"stage.x": -7990.0})
    assert list(rig.built.move_state.not_homed) == []
    assert "stage.x moves without having been homed" in caplog.text


# --- the focus of a light path


def _focused(rig: Rig) -> float:
    m = rig.built
    return run_autofocus(m.values, m.detector, m.autofocus_state, m.optics, rig.task)  # type: ignore[arg-type]


def _defocus(rig: Rig) -> float:
    return rig.built.optics_state.detectors["camera"].defocus_um


def test_where_it_was_in_focus_is_known_after_the_next_start(start: Callable[..., Rig]) -> None:
    """Through the light path it was focused through: defocus counts from there, not from where the
    design has it; and calibrating the axes takes it along."""
    rig = start()
    rig.home()
    rig.bring(X=-8000.0, Y=0.0, Z=REFERENCE["stage.z"] + 4.0)
    assert _defocus(rig) == pytest.approx(-40.0 + 4.0, abs=0.1)
    assert _focused(rig) == pytest.approx(REFERENCE["stage.z"] - 40.0, abs=0.5)
    (kept,) = rig.built.calibration_state.focus
    assert (kept.detector, dict(kept.swaps)) == ("camera", {})
    assert kept.light in ("led", "led_488")

    rig.calibrate_axes()
    (kept,) = rig.built.calibration_state.focus
    assert kept.at_um["stage.z"] == pytest.approx(REFERENCE["stage.z"], abs=0.01)
    assert _defocus(rig) == pytest.approx(0.0, abs=0.01)

    again = start()
    again.home()
    again.built.values.set({"stage.z": kept.at_um["stage.z"] + 7.0})
    assert _defocus(again) == pytest.approx(7.0, abs=0.01)


def test_the_focus_of_a_stage_that_was_not_homed_is_not_kept(start: Callable[..., Rig]) -> None:
    """The next start would look for it somewhere else; until then, it holds."""
    rig = start(zeros={"Z": REFERENCE["stage.z"] + 3.0})
    # As it is switched on: 3 um out of focus, wherever newswitch takes that to be.
    rig.built.values.stepped("stage.z", rig.built.values.counter("stage.z").zero_um)
    rig.built.values.set({"stage.z": rig.built.values["stage.z"] - 8.0})
    _focused(rig)
    assert _defocus(rig) == pytest.approx(0.0, abs=0.01)
    assert rig.built.calibration_state.focus == []


# --- a rig that is not built as designed


def test_a_rig_built_as_designed_is_not_complained_of(
    start: Callable[..., Rig], caplog: pytest.LogCaptureFixture
) -> None:
    """Measured, it is what the report says."""
    rig = start()
    with caplog.at_level(logging.WARNING):
        assert rig.calibrate_light_path() == []
    assert "not as designed" not in caplog.text
    seen = rig.built.optics_state.detectors["camera"]
    assert seen.calibrated and seen.pixel_um == pytest.approx(UM_PER_PIXEL, rel=0.01)


def _steps(**stated: float) -> Change:
    def change(data: dict[str, Any]) -> None:
        for axis, steps in stated.items():
            data["overrides"][f"frame-xyz/{axis.lower()}"]["steps_per_um"] = steps

    return change


def test_wrong_steps_are_found_by_the_light_path(
    start: Callable[..., Rig], caplog: pytest.LogCaptureFixture
) -> None:
    """The report's 8 steps per um where the lead screws take 3.2: every move is 2.5 times as long
    as commanded. It is said in the log and published, also after the next start."""
    wrong = _steps(X=-8.0, Y=-8.0)
    rig = start(wrong)
    with caplog.at_level(logging.WARNING):
        (said,) = rig.calibrate_light_path()
    assert "steps_per_um of stage.x is -8 and has to be -3.2" in said
    assert "steps_per_um of stage.y is -8 and has to be -3.2" in said
    assert f"camera is not as designed: {said}" in caplog.text
    assert rig.built.optics_state.detectors["camera"].pixel_um == pytest.approx(
        UM_PER_PIXEL / 2.5, rel=0.01
    )
    assert list(start().built.optics_state.detectors["camera"].off_design) == [said]


def test_an_inverted_axis_is_found_by_the_light_path(start: Callable[..., Rig]) -> None:
    """The sign of X' steps is wrong: the image follows it the other way."""
    (said,) = start(_steps(X=3.2)).calibrate_light_path()
    assert "stage.x is inverted (the sign of steps_per_um)" in said


def test_the_twin_of_a_design_that_is_wrong_is_found_out(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """The twin renders the microscope as described; newswitch is told of another: with a pixel 1.3
    times as large, and seen the other way along y."""
    instrument = spec.load(REFERENCE_INSTRUMENT)
    twin = twin_parts(instrument)
    assert twin.predictions is not None

    def other(one: Any) -> Any:  # noqa: ANN401 - a configuration
        x, y = one.pixel_to_stage
        return one.model_copy(
            update={
                "pixel_to_stage": (
                    tuple(1.3 * value for value in x),
                    tuple(-1.3 * value for value in y),
                )
            }
        )

    told = twin.predictions.model_copy(
        update={"configurations": tuple(map(other, twin.predictions.configurations))}
    )
    built = build_microscope(run_settings(tmp_path), instrument, replace(twin, predictions=told))
    with caplog.at_level(logging.WARNING):
        _calibrated(built)
    inverted, scale = built.optics_state.detectors["camera"].off_design
    assert "stage.y is inverted" in inverted
    assert "1.3" in scale and "along x and y" in scale
    assert caplog.text.count("camera is not as designed") == 2
