"""The twin of a setup from an optikit report: rendered from what the report says its optics do,
and calibrated as the rig is to be."""

from __future__ import annotations

import asyncio
import math
from collections.abc import Callable, Iterator
from dataclasses import replace
from pathlib import Path
from typing import Any

import numpy as np
import pytest
import yaml
from arkitekt_fastapi.testing import AsyncAgentTestClient
from koil import Koil
from newswitch.calibration.affine import calibrate_pixel_to_stage
from newswitch.calibration.axes import calibrate_axes
from newswitch.calibration.light_path import calibrate_light_path
from newswitch.instrument import devices
from newswitch.instrument.devices import Devices
from newswitch.instrument.errors import SpecError
from newswitch.instrument.spec import Instrument
from newswitch.managers.protocols.uc2 import UC2BusManager
from newswitch.microscope.parts import Microscope, bus_config
from newswitch.microscope.parts import build_microscope as build_real
from newswitch.routines.autofocus import run_autofocus
from newswitch.states.uc2 import UC2State

from optismall.twin.assumed import WELL_FILLED
from optismall.twin.parts import build_microscope, twin_parts
from optismall.twin.simulator import Simulator
from optismall.twin.truth import TRUTH
from optismall.twin.uc2_bus import VirtualUC2Bus, VirtualUC2BusConfig
from tests.conftest import edited, run_settings, small_camera, state_of, twin_app

#: Where the design has the sample in focus.
IN_FOCUS_UM = 5063.46
#: The LED that makes the sample fluoresce, and the one that shines through it, all the way up.
FLUORESCENCE = {"led_488.power": 50.0, "led.power": 0.0}
BRIGHTFIELD = {"led_488.power": 0.0, "led.power": 0.005}


class _Task:
    """What a routine reports to."""

    def progress(self, percent: int, message: str = "") -> None:
        """Not read."""

    def pausepoint(self) -> None:
        """Never paused."""


def _free(data: dict[str, Any]) -> None:
    """A stage that may move, z as far as the design needs it."""
    data["allow_motion"] = True
    data["overrides"]["frame-xyz/z"]["pos"] = {"max": 6000.0}


@pytest.fixture
def folder(setup_folder: Path) -> Path:
    """The committed setup, with a small camera and a stage that gets to the focus."""
    return edited(setup_folder, _free, small_camera)


@pytest.fixture
def found(folder: Path) -> Devices:
    """What its files say."""
    return devices.load(folder)


def _image(found: Devices, **there: float) -> np.ndarray:
    """What its twin's camera sees, in fluorescence and in focus unless `there` says otherwise."""
    state = {**found.instrument.initial_state(), **FLUORESCENCE, "stage.z": IN_FOCUS_UM}
    state |= {name.replace("__", "."): value for name, value in there.items()}
    return Simulator(found.instrument, found.predictions).render("camera", state).astype(float)


# --- what it sees


def test_it_is_sharp_where_the_design_has_the_focus(found: Devices) -> None:
    """Not where the stage counts 0, as a traced description has it."""
    sharpness = {
        z: float(np.var(np.diff(_image(found, stage__z=IN_FOCUS_UM + z), axis=1)))
        for z in (-30.0, -10.0, 0.0, 10.0, 30.0)
    }
    assert max(sharpness, key=lambda z: sharpness[z]) == 0.0
    assert sharpness[0.0] > 10.0 * sharpness[10.0] > 10.0 * sharpness[30.0]


def test_it_moves_as_the_design_says(found: Devices) -> None:
    """By the same arithmetic that calibrates a rig: size, turn and mirroring of a pixel."""
    assert found.predictions is not None
    step = 10.0
    frames = [_image(found), _image(found, stage__x=-8000.0 + step), _image(found, stage__y=step)]
    measured = np.array(calibrate_pixel_to_stage(*frames, step, step))[:2, :2]
    (designed,) = {one.linear for one in found.predictions.configurations}
    assert measured == pytest.approx(np.array(designed), abs=0.002 * 0.1211)


def test_both_lights_show_the_same_beads(found: Devices) -> None:
    """Bright on black, and dark on bright: neither saturated at full power."""
    emitted, passed = _image(found), _image(found, **_named(BRIGHTFIELD))
    assert np.median(emitted) == pytest.approx(100.0, abs=3.0)  # a camera's offset
    assert np.median(passed) == pytest.approx(100.0 + WELL_FILLED * 30_000 / 0.46, rel=0.01)
    assert emitted.max() < 65535.0 and passed.max() < 65535.0
    assert np.corrcoef(emitted.ravel(), passed.ravel())[0, 1] < -0.9


def _named(values: dict[str, float]) -> dict[str, float]:
    return {name.replace(".", "__"): value for name, value in values.items()}


def test_nothing_is_seen_without_light(found: Devices) -> None:
    """But the camera's own noise."""
    dark = _image(found, led_488__power=0.0)
    assert dark.mean() == pytest.approx(100.0, abs=0.1) and dark.std() < 5.0


# --- what newswitch is told


def test_what_the_twin_assumes_stays_its_own(found: Devices) -> None:
    """newswitch runs on what the report says, and knows no brightness: as on the rig."""
    parts = twin_parts(found.instrument, predictions=found.predictions)
    assert parts.predictions is found.predictions and found.predictions is not None
    assert all(one.signal is None for one in found.predictions.configurations)
    simulator = Simulator(found.instrument, found.predictions)
    assert simulator.instrument.cubes["camera"].element.readout is not None
    assert found.instrument.cubes["camera"].element.readout is None
    assert found.instrument.sample_holder("stage").simulations == {}


def test_it_publishes_no_brightness(found: Devices, tmp_path: Path) -> None:
    """The twin runs, and its channels say so."""
    built = build_microscope(
        run_settings(tmp_path), found.instrument, predictions=found.predictions
    )
    assert built.optics_state.detectors["camera"].expected_counts is None
    assert {channel.source for channel in built.optics_state.channels} == {"led_488", "led"}
    built.values.set({**FLUORESCENCE, "stage.z": IN_FOCUS_UM})
    frame = built.detector.capture_image("camera").data
    detector = built.detector.state.get("camera")
    assert frame.dtype == np.dtype(detector.data_type) and frame.max() > 10_000


# --- calibrated as a rig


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


def _bus(instrument: Instrument, state: UC2State) -> UC2BusManager:
    config = VirtualUC2BusConfig.from_board(bus_config(instrument.hardware))
    return _Bus(state=state, config=config)


@pytest.fixture
def rig(folder: Path, tmp_path: Path) -> Iterator[Callable[[], Microscope]]:
    """Start the twin with the rig's own drivers, on a virtual board; as ``just twin`` does."""

    def starting() -> Microscope:
        found = devices.load(folder)
        parts = twin_parts(found.instrument, "virtual", found.predictions)
        settings = run_settings(tmp_path)
        return build_real(settings, found.instrument, replace(parts, bus=_bus))

    with Koil():
        yield starting


def _calibrate_light_path(m: Microscope) -> None:
    calibrate_light_path(
        m.optics, m.metadata, m.calibration, m.values, m.detector, m.detector_state
    )


def _bring_into_view(m: Microscope, z_off_um: float) -> None:
    """Home the stage, and take it to the point the design was traced with, lit."""
    m.values.home(m.values.moves_of("stage"))
    there = {"stage.x": -8000.0, "stage.y": 0.0, "stage.z": IN_FOCUS_UM + z_off_um}
    m.values.set({**FLUORESCENCE, **there})


def test_the_whole_calibration_runs_on_the_twin(rig: Callable[[], Microscope]) -> None:
    """Homing, focus, where the motors count from, and the light path: on a twin that is built as
    designed, each finds just that."""
    m = rig()
    _bring_into_view(m, z_off_um=4.0)
    focused = run_autofocus(m.values, m.detector, m.autofocus_state, m.optics, _Task())  # type: ignore[arg-type]
    assert focused == pytest.approx(IN_FOCUS_UM, abs=1.0)

    axes = calibrate_axes(
        m.optics,
        m.calibration,
        m.calibration_state,
        m.space,
        m.values,
        m.detector,
        _Task(),  # type: ignore[arg-type]
    )
    assert {one.move: one.shift_um for one in axes} == pytest.approx(
        {"stage.x": 0.0, "stage.y": 0.0, "stage.z": 0.0}, abs=1.0
    )

    _calibrate_light_path(m)
    seen = m.optics_state.detectors["camera"]
    assert seen.pixel_um == pytest.approx(0.12115, rel=0.005)
    assert list(seen.off_design) == []


def test_what_the_truth_hides_is_found(folder: Path, rig: Callable[[], Microscope]) -> None:
    """A camera screwed in 2 degrees askew, which no file newswitch reads says."""
    truth = {"camera_rotation_deg": {"camera": 2.0}}
    (folder / TRUTH).write_text(yaml.safe_dump(truth), encoding="utf-8")
    m = rig()
    _bring_into_view(m, z_off_um=0.0)
    _calibrate_light_path(m)
    (xx, _), (yx, _) = m.optics_state.detectors["camera"].pixel_to_stage
    assert abs(math.degrees(math.atan(yx / xx))) == pytest.approx(2.0, abs=0.1)


def test_an_error_that_takes_tracing_is_refused(folder: Path, found: Devices) -> None:
    """Rather than left out without a word."""
    (folder / TRUTH).write_text("objective_focal_error: 1.1", encoding="utf-8")
    with pytest.raises(SpecError, match="objective_focal_error takes tracing"):
        Simulator(found.instrument, found.predictions)


# --- served


def test_it_is_served(folder: Path, tmp_path: Path) -> None:
    """In FastAPI mode, on the twin ``just dev optismall.simulate:create`` runs."""

    async def served() -> tuple[Any, Any]:
        settings = run_settings(tmp_path, instrument=folder)
        async with AsyncAgentTestClient(twin_app(settings)) as client:
            return await state_of(client, "optics"), await state_of(client, "detector")

    optics, detectors = asyncio.run(served())
    assert {channel["source"] for channel in optics["channels"]} == {"led_488", "led"}
    assert [one["manufacturer"] for one in detectors["detectors"]] == ["simulated"]
