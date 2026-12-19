"""Tests for choosing the detector manager (`build_detector_manager`) and closing it.

Cameras through uc2_cam_py are used on real hardware, for what the description's
``hardware.cameras`` names; a twin (optismall) hands in rendered detectors instead. The test with a real (simulated) uc2_cam_py camera is skipped without
the extra "camera".
"""

from __future__ import annotations

import logging
import sys
import threading
from pathlib import Path

import pytest
import yaml
from optismall.twin import parts as twin
from optismall.twin.detector import SimulatedDetectorManager

from newswitch import general_config
from newswitch.actions.detector import close_detector
from newswitch.infra.streaming import FrameBroadcaster
from newswitch.instrument import spec
from newswitch.managers.protocols import DetectorManager
from newswitch.microscope.parts import build_detector_manager
from newswitch.settings import Settings
from newswitch.states.detector import DetectorState
from tests.conftest import run_settings

#: One simulated uc2_cam_py camera and nothing else.
CAM_TEST = Path(__file__).parents[2] / "configs" / "setups" / "cam-test"

#: Modules that import uc2_cam_py; removed so a test can make the import fail.
CAMERA_MODULES = (
    "uc2_cam_py",
    "newswitch.managers.drivers.uc2.uc2_detector",
)


@pytest.fixture
def camera_instrument() -> spec.Instrument:
    """The instrument `CAM_TEST`."""
    return spec.load(CAM_TEST)


def _build(
    config: Settings, instrument: spec.Instrument, mode: twin.Mode | None = None
) -> DetectorManager:
    """Call `build_detector_manager` with a fresh state, at the instrument's initial values: on the
    twin run as `mode` says, or real (None)."""
    return build_detector_manager(
        config,
        instrument,
        DetectorState(),
        instrument.initial_state,
        lambda name, value: None,
        None if mode is None else twin.twin_parts(instrument, mode),
    )


def _settings(tmp_path: Path) -> Settings:
    """Settings of `CAM_TEST`, recording into `tmp_path`.

    The debug window is off (the general configuration, see the autouse fixture `log_dir`): no
    window may pop up during the tests.
    """
    return run_settings(tmp_path, instrument=CAM_TEST)


def test_simulated_it_renders_from_the_optics(
    tmp_path: Path, camera_instrument: spec.Instrument
) -> None:
    """On its twin, a wired camera is not opened: the twin renders what it would see."""
    manager = _build(_settings(tmp_path), camera_instrument, "everything")
    assert isinstance(manager, SimulatedDetectorManager)
    assert [detector.name for detector in manager.state.detectors] == ["sim_cam"]


def test_missing_camera_library_falls_back(
    tmp_path: Path,
    camera_instrument: spec.Instrument,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Wired cameras without uc2_cam_py, on a twin run beside what is wired: the optics stand in,
    with a warning."""
    for name in CAMERA_MODULES:
        monkeypatch.delitem(sys.modules, name, raising=False)
    monkeypatch.setitem(sys.modules, "uc2_cam_py", None)  # makes the import fail
    with caplog.at_level(logging.WARNING, logger=twin.logger.name):
        manager = _build(_settings(tmp_path), camera_instrument, "unwired")
    assert isinstance(manager, SimulatedDetectorManager)
    assert "uv sync --extra camera" in caplog.text


def test_on_a_real_run_a_missing_library_stops_the_start(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    camera_instrument: spec.Instrument,
) -> None:
    """Rendered images would pass for what the camera sees."""
    for name in CAMERA_MODULES:
        monkeypatch.delitem(sys.modules, name, raising=False)
    monkeypatch.setitem(sys.modules, "uc2_cam_py", None)  # makes the import fail
    with pytest.raises(spec.SpecError, match="uv sync --extra camera"):
        _build(_settings(tmp_path), camera_instrument)


def test_real_hardware_opens_the_cameras(
    tmp_path: Path, camera_instrument: spec.Instrument
) -> None:
    """On real hardware wired cameras open through uc2_cam_py; shutdown closes them."""
    pytest.importorskip("uc2_cam_py")
    from newswitch.managers.drivers.uc2.uc2_detector import UC2DetectorManager

    manager = _build(_settings(tmp_path), camera_instrument)
    try:
        assert isinstance(manager, UC2DetectorManager)
        assert isinstance(manager, DetectorManager)
        (detector,) = manager.state.detectors
        assert (detector.name, detector.plane()) == ("sim_cam", (480, 640))  # rows, columns
        assert (detector.serial_number, detector.connection_type) == ("SIM-0001", "USB3")
        assert not detector.is_recording  # no debug window: nobody holds it
    finally:
        close_detector(manager)
    with pytest.raises(RuntimeError, match="closed"):
        manager.capture_image("sim_cam")


def test_camera_debug_window_is_passed_on(
    tmp_path: Path, camera_instrument: spec.Instrument, monkeypatch: pytest.MonkeyPatch
) -> None:
    """camera_debug_window of the general configuration reaches uc2_cam_py, and the camera acquires for
    the window.

    Without a display, so uc2_cam_py only logs an error instead of opening the window.
    """
    pytest.importorskip("uc2_cam_py")
    from newswitch.managers.drivers.uc2.uc2_detector import UC2DetectorManager

    config = yaml.safe_load(general_config.GENERAL_CONFIG_FILE.read_text(encoding="utf-8"))
    config["camera_debug_window"] = True
    switched_on = tmp_path / "config.yaml"
    switched_on.write_text(yaml.safe_dump(config), encoding="utf-8")
    monkeypatch.setattr(general_config, "GENERAL_CONFIG_FILE", switched_on)
    monkeypatch.delenv("DISPLAY", raising=False)
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    manager = _build(_settings(tmp_path), camera_instrument)
    try:
        assert isinstance(manager, UC2DetectorManager)
        assert manager._cameras["sim_cam"].camera._debug_window is not None
        assert manager.state.get("sim_cam").is_recording
    finally:
        close_detector(manager)


def test_close_detector_ends_the_simulated_live_loop(
    tmp_path: Path, camera_instrument: spec.Instrument
) -> None:
    """The shutdown hook closes any detector manager; a simulated one ends its live loop."""
    manager = _build(_settings(tmp_path), camera_instrument, "everything")
    live = threading.Thread(target=manager.acquire_live, args=(FrameBroadcaster(),), daemon=True)
    live.start()
    close_detector(manager)
    live.join(timeout=2.0)
    assert not live.is_alive()
