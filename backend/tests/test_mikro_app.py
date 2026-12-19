"""A mikro in FastAPI mode: its client lives as long as the agent."""

import asyncio
import time
from pathlib import Path
from typing import Self

import pytest
from arkitekt import App
from fastapi.testclient import TestClient
from optismall.twin.parts import twin_parts

from main_fastapi import create_fastapi_registry
from newswitch.infra.accounts.auth import AllowAllAuthenticator
from newswitch.infra.mikro.connection import MikroConnection
from newswitch.instrument import spec
from newswitch.microscope.run import Run
from tests.conftest import CAM_TEST, run_settings, twin_app

pytest.importorskip("mikro")

from newswitch.infra.mikro import app as mikro_app
from newswitch.infra.mikro.store import MikroDatasetStore


class FakeClient:
    """What a connection hands out: records being entered and left."""

    def __init__(self) -> None:
        """Neither yet."""
        self.events: list[str] = []

    async def __aenter__(self) -> Self:
        """Entered."""
        self.events.append("entered")
        return self

    async def __aexit__(self, *_: object) -> None:
        """Left."""
        self.events.append("left")


def test_the_client_lives_as_long_as_the_agent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Entered when the hook starts, left when it finishes."""
    client = FakeClient()
    connection = MikroConnection("http://mikro", "http://data", "token")
    monkeypatch.setattr(MikroConnection, "client", lambda self: client)
    twin = twin_parts(spec.load(CAM_TEST))
    run = Run.of(run_settings(tmp_path, instrument=CAM_TEST), connection, twin)

    async def lifetime() -> None:
        hook = mikro_app.provide_mikro(run)
        store = await anext(hook)
        assert isinstance(store, MikroDatasetStore) and store.client is client
        assert client.events == ["entered"]
        with pytest.raises(StopAsyncIteration):
            await anext(hook)

    asyncio.run(lifetime())
    assert client.events == ["entered", "left"]


def test_a_started_agent_enters_and_leaves_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Through the real start and stop of the served agent, not just the hook."""
    client = FakeClient()
    connection = MikroConnection("http://mikro", "http://data", "token")
    monkeypatch.setattr(MikroConnection, "from_env", classmethod(lambda cls, *_: connection))
    monkeypatch.setattr(MikroConnection, "client", lambda self: client)

    app = twin_app(run_settings(tmp_path, instrument=CAM_TEST), AllowAllAuthenticator())
    with TestClient(app):
        for _ in range(250):
            if client.events:
                break
            time.sleep(0.02)
        assert client.events == ["entered"]
    assert client.events == ["entered", "left"]


def test_it_is_merged_only_when_asked_for() -> None:
    """Without a mikro nothing of it is registered."""
    assert "provide_mikro" not in _hooks(create_fastapi_registry(None))
    assert "provide_mikro" in _hooks(create_fastapi_registry(None, with_mikro=True))
    assert "provide_mikro" not in _hooks(create_fastapi_registry(None))


def _hooks(app: App) -> set[str]:
    return set(app.registry.hooks_registry.startup_hooks)
