"""A microscope made from an optikit report, run: ``configs/setups/frame-fluorescence-hik`` with a
camera uc2_cam_py simulates in place of its HIK, and a board that is not there, in both modes."""

from __future__ import annotations

import asyncio
import time
from pathlib import Path
from typing import Any

import pytest
from arkitekt_fastapi.testing import AsyncAgentTestClient
from fastapi.testclient import TestClient
from optismall.twin.uc2_bus import VirtualUC2Bus, VirtualUC2BusConfig

pytest.importorskip("uc2_cam_py")

from main_fastapi import create_app
from newswitch.actions.detector import capture_image
from newswitch.infra.accounts.auth import AllowAllAuthenticator
from newswitch.infra.streaming.lovekit import LovekitSink
from newswitch.instrument.setup import SETUP_FILE
from newswitch.instrument.spec import Instrument
from newswitch.managers.protocols.uc2 import UC2BusManager
from newswitch.microscope.parts import Parts, bus_config
from newswitch.microscope.run import Run
from newswitch.settings import CONFIG_ENV_VAR
from newswitch.states.uc2 import UC2State
from tests.conftest import collect_until_completed, edited, run_settings, state_of


def _simulated(data: dict[str, Any]) -> None:
    """The HIK's sensor, as uc2_cam_py pretends to have one."""
    data["overrides"]["camera"]["manufacturer"] = "Simulated"
    data["additions"]["camera"]["vendor_options"] = {
        "sensor_width": 3072,
        "sensor_height": 2048,
        "frame_rate": 163.0,
    }


def _no_board(instrument: Instrument, state: UC2State) -> UC2BusManager:
    """What answers as the board of `instrument`, with its node map."""
    config = VirtualUC2BusConfig.from_board(bus_config(instrument.hardware))
    return VirtualUC2Bus(state=state, config=config)


@pytest.fixture
def folder(setup_folder: Path) -> Path:
    """The setup, with a camera that can be opened anywhere."""
    return edited(setup_folder, _simulated)


@pytest.fixture
def parts() -> Parts:
    """Nothing handed in but the board: the camera, the drivers and the predictions are real."""
    return Parts(bus=_no_board)


def test_an_image_is_as_large_as_the_report_says(
    folder: Path, parts: Parts, tmp_path: Path
) -> None:
    """Taken with the real camera manager; its size on the sample is from the Jacobian."""
    built = Run.of(run_settings(tmp_path, instrument=folder), parts=parts).microscope
    assert built.detector is not None and built.acquisition is not None
    try:
        (frame,) = capture_image(built.detector, built.acquisition)
        assert frame.metadata.fov_width == pytest.approx(372.2, abs=0.1)
        seen = built.optics_state.detectors["camera"]
        assert seen.pixel_um == pytest.approx(0.1211, abs=1e-4)
        assert (seen.expected_counts, seen.read_noise_counts) == (None, None)
        assert seen.defocus_um == pytest.approx(5000.0 - 5063.46, abs=0.01)
    finally:
        built.detector.close()


def test_fastapi_runs_it(folder: Path, parts: Parts, tmp_path: Path) -> None:
    """Every state is published; the stage is there, and is kept from moving."""
    settings = run_settings(tmp_path, instrument=folder / SETUP_FILE)
    app = create_app(settings, AllowAllAuthenticator(), parts=parts)

    async def run() -> None:
        async with AsyncAgentTestClient(app) as client:
            detectors = (await state_of(client, "detector"))["detectors"]
            assert [one["name"] for one in detectors] == ["camera"]
            assert (await state_of(client, "uc2"))["boards"] == ["frame_hat"]
            optics = await state_of(client, "optics")
            assert sorted(one["source"] for one in optics["channels"]) == ["led", "led_488"]

            lit = await client.assign("tune", {"name": "led.power", "to": 0.002})
            events = await collect_until_completed(client, lit.task_id)
            assert events and events[-1].event_type == "COMPLETED", events[-1:]

            moved = await client.assign("move", {"targets": {"stage.x": -7990.0}})
            events = await collect_until_completed(client, moved.task_id)
            assert events and events[-1].event_type in ("FAILED", "CRITICAL"), events[-1:]
            assert "allow_motion" in str(events[-1]), events[-1]

    asyncio.run(run())


def test_fastapi_calibrates_its_axes(folder: Path, parts: Parts, tmp_path: Path) -> None:
    """Homed over the board, whose events come in meanwhile; the reference point is then taken to
    be in view where the stage stands, and stays there for whoever looks at the state."""

    def free(data: dict[str, Any]) -> None:
        data["allow_motion"] = True
        data["overrides"]["frame-xyz/z"]["pos"] = {"max": 6000.0}

    settings = run_settings(tmp_path, instrument=edited(folder, free))
    app = create_app(settings, AllowAllAuthenticator(), parts=parts)

    async def run() -> None:
        async with AsyncAgentTestClient(app) as client:
            await state_of(client, "move")
            for action, arguments, ends in (
                ("calibrate_axes", {}, "home the stage first"),
                ("home_stage", {"stage": "stage"}, None),
                ("calibrate_axes", {"moves": ["stage.x", "stage.y"]}, None),
            ):
                task = await client.assign(action, arguments)
                events = await collect_until_completed(client, task.task_id, timeout=20.0)
                if ends is None:
                    assert events and events[-1].event_type == "COMPLETED", events[-1:]
                else:
                    assert events and ends in str(events[-1]), events[-1:]

            axes = (await state_of(client, "calibration"))["axes"]
            assert {one["move"]: one["shift_um"] for one in axes} == {
                "stage.x": 2000.0,
                "stage.y": 10000.0,
            }
            await asyncio.sleep(0.2)  # what the board still says
            moves = (await state_of(client, "move"))["moves"]["stage"]
            assert (moves["x"]["current"], moves["y"]["current"]) == (-8000.0, 0.0)
            assert (moves["x"]["minimum"], moves["x"]["maximum"]) == (-8000.0, 10000.0)

    asyncio.run(run())


def test_fastapi_publishes_every_state_of_it(folder: Path, parts: Parts, tmp_path: Path) -> None:
    """As of any other microscope."""
    from tests.test_registry import EVERY_STATE

    settings = run_settings(tmp_path, instrument=folder)
    with TestClient(create_app(settings, AllowAllAuthenticator(), parts=parts)) as client:
        published: set[str] = set()
        for _ in range(250):
            states = client.get("/states").json()["states"]
            published = {name for name, state in states.items() if state["initialized"]}
            if published == EVERY_STATE:
                break
            time.sleep(0.02)
        assert published == EVERY_STATE


def test_the_agent_runs_it(folder: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Named as any other microscope; its camera is a stream, its optics are the report's."""
    pytest.importorskip("lovekit")
    from app import load_run, provide_lovekit_sink

    monkeypatch.setenv(CONFIG_ENV_VAR, str(folder))
    current = load_run()
    assert current.instrument.name == folder.name
    assert current.predictions is not None
    assert current.predictions.design == current.instrument.design_hash()
    sink, _ = asyncio.run(provide_lovekit_sink(current))
    assert isinstance(sink, LovekitSink)
    assert [(one.detector, one.key) for one in sink.cameras] == [("camera", "camera")]
