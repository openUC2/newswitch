"""Pytest configuration and shared fixtures for newswitch tests.

The microscope the tests run on is the complete reference microscope
(`newswitch.reference.REFERENCE_INSTRUMENT`: every part), on its twin (optismall), with every folder
under the test's ``tmp_path``:

- `settings`: the settings of such a run;
- `microscope`: its parts, built (`newswitch.microscope.parts.build_microscope`, with the twin's
  parts: `optismall.twin.parts`): managers and states wired exactly as the app wires them, no
  hand-wiring;
- `registry_names`: what newswitch registers (states, actions), the same on every microscope;
- `virtual_microscope_app`: the full FastAPI app, for tests that talk to the agent.
"""

import asyncio
import logging
import shutil
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import numpy as np
import pytest
import yaml
from arkitekt_fastapi.testing import AsyncAgentTestClient, BufferedEvent
from fastapi import FastAPI
from optismall.predictions import predict
from optismall.twin.parts import build_microscope, twin_parts

from main_fastapi import create_app, create_fastapi_registry
from newswitch import general_config, logging_setup
from newswitch.infra.accounts.auth import AllowAllAuthenticator
from newswitch.infra.streaming import FrameBroadcaster
from newswitch.instrument import devices, spec
from newswitch.instrument.setup import SETUP_FILE
from newswitch.microscope.parts import Microscope, Parts
from newswitch.models.acquisition import (
    AcquisitionChannel,
    AcquisitionPlan,
    AcquisitionPosition,
    AcquisitionStack,
)
from newswitch.reference import REFERENCE_INSTRUMENT
from newswitch.settings import Settings
from newswitch.user_config import USER_ENV_VAR

#: The smallest microscope: one simulated camera, nothing else. For tests that need a run of some
#: instrument, and nothing of it in particular (auth, accounts, routes).
CAM_TEST = Path(__file__).parents[2] / "configs" / "setups" / "cam-test"
#: A microscope that is an optikit report and a ``setup.yaml``: board, stage, two lights, a camera.
REPORT_SETUP = Path(__file__).parents[2] / "configs" / "setups" / "frame-fluorescence-hik"

#: What is done to the content of a YAML file, for a test.
Change = Callable[[dict[str, Any]], Any]


async def _listen_losing_nothing(self: AsyncAgentTestClient) -> None:
    """`AsyncAgentTestClient._ws_listener`, without losing what comes slowly.

    arkitekt_fastapi's waits for each message with ``wait_for(run_in_executor(receive), 0.1)``:
    when the 0.1 s pass, the wait is given up but its thread still receives, and the next message
    goes to it and is dropped. On a slow machine a task's result went that way (its YIELD, while
    its COMPLETED came). Here a receive that is still waited for is kept, not given up.
    """
    loop = asyncio.get_running_loop()

    def receive() -> str | None:
        try:
            return self._websocket.receive_text() if self._websocket is not None else None
        except Exception:  # noqa: BLE001 - the socket closed: the listener ends, as arkitekt's
            return None

    pending: asyncio.Future[str | None] | None = None
    while not self._stop_ws.is_set():
        if pending is None:
            pending = loop.run_in_executor(None, receive)
        done, _ = await asyncio.wait({pending}, timeout=0.1)
        if not done:
            continue
        data, pending = pending.result(), None
        if data is None:
            break
        event = BufferedEvent.from_json(data)
        self._buffer.add(event)
        await self._event_queue.put(event)


@pytest.fixture(autouse=True)
def agent_test_client_losing_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    """Every agent test client listens with `_listen_losing_nothing`."""
    monkeypatch.setattr(AsyncAgentTestClient, "_ws_listener", _listen_losing_nothing)


@pytest.fixture(autouse=True)
def views_beside_copies(tmp_path: Path) -> None:
    """A description names its views relative to itself, so copies of one keep them in reach."""
    for folder in (tmp_path, tmp_path.parent):
        link = folder / "views"
        if not link.exists():
            link.symlink_to(Path(__file__).parents[2] / "configs" / "setups" / "views")


@pytest.fixture(autouse=True)
def nobody_in_particular(monkeypatch: pytest.MonkeyPatch) -> None:
    """The tests run for the default user, whoever the shell they are started in is set to."""
    monkeypatch.delenv(USER_ENV_VAR, raising=False)


@pytest.fixture(autouse=True)
def log_dir(
    monkeypatch: pytest.MonkeyPatch, tmp_path_factory: pytest.TempPathFactory
) -> Iterator[Path]:
    """Logging into a folder of the test's own, undone afterwards: no test writes backend.log.

    `general_config.GENERAL_CONFIG_FILE` is a copy of the committed file whose log file is
    in that folder, and relative log files (the fallback included) go there too. Its
    ``camera_debug_window`` is off, whatever the committed file says: no window may pop up
    during the tests (`test_detector_selection` switches it on itself). Afterwards only
    what `configure_logging` installed is removed: pytest attaches handlers of its own to the
    root logger and removes them itself.
    """
    folder = tmp_path_factory.mktemp("log")
    config = yaml.safe_load(general_config.GENERAL_CONFIG_FILE.read_text(encoding="utf-8"))
    config["log_file_path"] = str(folder / "backend.log")
    config["camera_debug_window"] = False
    copy = tmp_path_factory.mktemp("general") / "config.yaml"
    copy.write_text(yaml.safe_dump(config), encoding="utf-8")
    monkeypatch.setattr(general_config, "GENERAL_CONFIG_FILE", copy)
    monkeypatch.setattr(logging_setup, "LOG_DIR", folder)

    root = logging.getLogger()
    root_level = root.level
    library_names = (*logging_setup.UVICORN_LOGGERS, logging_setup.CONSOLE)
    libraries = {
        name: (list(lg.handlers), lg.level, lg.propagate)
        for name, lg in ((name, logging.getLogger(name)) for name in library_names)
    }
    yield folder
    for handler in logging_setup._installed:
        root.removeHandler(handler)
        handler.close()
    logging_setup._installed.clear()
    console = logging.getLogger(logging_setup.CONSOLE)
    for handler in logging_setup._console_installed:
        console.removeHandler(handler)
        handler.close()
    logging_setup._console_installed.clear()
    root.setLevel(root_level)
    logging.captureWarnings(False)
    for name, (handlers, level, propagate) in libraries.items():
        library_logger = logging.getLogger(name)
        library_logger.handlers[:] = handlers
        library_logger.setLevel(level)
        library_logger.propagate = propagate


@pytest.fixture
def setup_folder(tmp_path: Path) -> Path:
    """A copy of `REPORT_SETUP`, to change (`edited`)."""
    return Path(shutil.copytree(REPORT_SETUP, tmp_path / REPORT_SETUP.name))


def _edit(path: Path, change: Change) -> None:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    data.pop("assemblies", None)  # large, and not read
    change(data)
    path.write_text(yaml.safe_dump(data), encoding="utf-8")


def edited(folder: Path, setup: Change = lambda _: None, report: Change | None = None) -> Path:
    """`folder`, a copy of `REPORT_SETUP`, with its ``setup.yaml`` and its report changed."""
    _edit(folder / SETUP_FILE, setup)
    if report is not None:
        _edit(folder / f"{REPORT_SETUP.name}.report.yml", report)
    return folder


#: A camera's pixels, fewer than the HIK's of `REPORT_SETUP`: the same field in the middle of it.
SMALL_CAMERA = (768, 512)


def small_camera(report: dict[str, Any]) -> None:
    """`REPORT_SETUP`'s report with a camera of `SMALL_CAMERA`: its images take a sixteenth of the
    time."""
    for device in report["devices"].values():
        if "pixelcount" in device:
            device["pixelcount"] = list(SMALL_CAMERA)
    for path in report["sequences"].values():
        if path.get("coordinates"):
            path["coordinates"]["at_rest_px"] = [size / 2 for size in SMALL_CAMERA]
            path["coordinates"]["image"]["pixelcount"] = list(SMALL_CAMERA)
    for detector in report["detectors"].values():
        detector["pixelcount"] = list(SMALL_CAMERA)


def wired_only(data: dict[str, Any], actuators: dict[str, Any], **hardware: Any) -> None:  # noqa: ANN401
    """Wire a description with `actuators` alone: what names another then names none, and is unwired."""
    data["hardware"] = {"actuators": actuators, **hardware}
    for cube in data["cubes"].values():
        for verb in ("moves", "swaps", "tunes"):
            for variable in cube.get(verb, {}).values():
                if variable.get("actuator") not in actuators:
                    variable.pop("actuator", None)


def run_settings(tmp_path: Path, **changes: Any) -> Settings:  # noqa: ANN401
    """Settings without an instrument, everything written under `tmp_path`."""
    return Settings(
        **{
            "db_path": str(tmp_path / "agent.db"),
            "image_dir": tmp_path / "images",
            "cache_dir": tmp_path / "cache",
            "calibration_dir": tmp_path / "calibration",
            "camera_recording_dir": tmp_path / "recordings",
            **changes,
        }
    )


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    """Settings on the reference microscope, everything written under `tmp_path`."""
    return run_settings(tmp_path, instrument=REFERENCE_INSTRUMENT)


@pytest.fixture
def microscope(settings: Settings) -> Microscope:
    """The reference microscope's parts, on its twin, built as the app builds them."""
    return build_microscope(settings, spec.load(REFERENCE_INSTRUMENT))


def real(instrument: spec.Instrument) -> Parts:
    """Nothing handed in but the predictions, traced now: `instrument` as a real run builds it,
    whether or not predictions.yml lies beside it."""
    return Parts(predictions=predict(instrument))


def registry_names() -> tuple[set[str], set[str]]:
    """The states and actions newswitch registers in FastAPI mode (no app, no startup): the same
    whatever its instrument."""
    registry = create_fastapi_registry(None).registry.snapshot()
    actions = {impl.interface or impl.definition.name for impl in registry.get_implementations()}
    return set(registry.states), actions


# AsyncAgentTestClient.collect_until_done() stops at "COMPLETED" only, so a task that
# fails would run out the clock. Poll for every terminal event type instead.
TERMINAL_EVENT_TYPES = {"COMPLETED", "FAILED", "CRITICAL", "CANCELLED"}


@pytest.fixture
def virtual_microscope_app(settings: Settings) -> FastAPI:
    """The FastAPI app of the reference microscope (on its twin, every action registered)."""
    # Authentication is bypassed rather than satisfied: AsyncAgentTestClient hardcodes
    # its websocket init payload, so there is no seam to hand it a token through.
    return twin_app(settings)


def twin_app(
    settings: Settings,
    authenticator: Any = None,  # noqa: ANN401 - an Authenticator
    mode: str = "everything",
) -> FastAPI:
    """The FastAPI app of `settings`' instrument, on its twin run as `mode` says; anyone is let
    in, unless `authenticator` says otherwise."""
    found = devices.load(settings.instrument)
    parts = twin_parts(found.instrument, mode, found.predictions)  # type: ignore[arg-type]
    return create_app(settings, authenticator or AllowAllAuthenticator(), parts=parts)


async def state_of(client: AsyncAgentTestClient, name: str, timeout: float = 10.0) -> Any:  # noqa: ANN401
    """The state `name` as the agent serves it, once it is there: the client is let in while the
    startup hooks still run, and a state is published by one of them.

    Between the state being set and the agent holding what it serves of it, arkitekt_fastapi
    raises AgentException ("No shrunk state found") rather than its 404: waited out as well.

    Raises:
        TimeoutError: It was not published within `timeout` seconds.
    """
    from arkitekt_spec.declare.agents.errors import AgentException

    deadline = time.monotonic() + timeout
    while True:
        try:
            served = (await client.get(f"/states/{name}")).json()
        except AgentException as not_yet:
            served = str(not_yet)
        if isinstance(served, dict) and "state" in served:
            return served["state"]
        if time.monotonic() > deadline:
            raise TimeoutError(f"the state {name} was not published in time: {served}")
        await asyncio.sleep(0.02)


async def collect_until_completed(
    client: AsyncAgentTestClient, task_id: str, timeout: float = 5.0
) -> list[BufferedEvent]:
    """Collect events for a task until its terminal event (COMPLETED/FAILED/etc.) arrives."""
    collected: list[BufferedEvent] = []
    deadline = asyncio.get_event_loop().time() + timeout
    while True:
        remaining = deadline - asyncio.get_event_loop().time()
        if remaining <= 0:
            break
        event = await client.receive_event(timeout=remaining)
        if event is None:
            break
        collected.append(event)
        if event.task == task_id and event.event_type in TERMINAL_EVENT_TYPES:
            break

    return collected


def acquisition(
    channels: list[AcquisitionChannel],
    planes: list[float] | None = None,
    times: int = 1,
    places: tuple[tuple[float, float], ...] = ((0.0, 0.0),),
    z: float = 0.0,
    name: str = "run",
    **rest: Any,  # noqa: ANN401
) -> AcquisitionPlan:
    """The same stack of `channels` at every place, every time."""
    return AcquisitionPlan(
        channels=channels,
        positions=[
            AcquisitionPosition(set_to={"stage.x": x, "stage.y": y, "stage.z": z})
            for x, y in places
        ],
        stack=AcquisitionStack(offsets=planes or []),
        times=times,
        name=name,
        **rest,
    )


class RecordingBroadcaster(FrameBroadcaster):
    """Frame broadcaster that keeps everything it is sent."""

    def __init__(self) -> None:
        """Start with nothing sent."""
        super().__init__()
        self.sent: list[tuple[str, np.ndarray]] = []

    def broadcast_sync(self, detector: str, frame: np.ndarray) -> None:
        """Keep the frame."""
        self.sent.append((detector, frame))


def wait_until(condition: Callable[[], bool], timeout: float = 5.0) -> None:
    """Poll `condition` until it holds.

    Raises:
        TimeoutError: It did not hold within `timeout` seconds.
    """
    deadline = time.monotonic() + timeout
    while not condition():
        if time.monotonic() > deadline:
            raise TimeoutError("condition not met in time")
        time.sleep(0.005)
