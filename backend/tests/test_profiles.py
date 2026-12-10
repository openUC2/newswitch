"""Offline profile selection, access controls and recovery of a real virtual worker."""

from collections.abc import Iterator
from contextlib import contextmanager
import os
from pathlib import Path
import socket
import subprocess
import sys
import time

import httpx
import pytest

from newswitch.config_io import ConfigError
from newswitch.profiles import DEFAULT, MAX_BYTES, ProfileConflict, ProfileStore
from newswitch.users import Role, UserStore

YAML = b"# retain this comment\nnewswitch_version: v1.0.2\ndevices: {}\n"
BACKEND = Path(__file__).resolve().parents[1]


def test_interrupted_switch(tmp_path: Path) -> None:
    """A power interruption cannot promote or delete a pending profile."""
    store = ProfileStore(tmp_path)
    first = store.add("First", YAML)
    second = store.add("Second", YAML)
    store.select(first)
    assert store.boot("try").read_bytes() == YAML
    store.confirm()
    store.select(second)
    with pytest.raises(ProfileConflict):
        store.select(DEFAULT)
    for protected in (DEFAULT, first, second):
        with pytest.raises(ProfileConflict):
            store.remove(protected)

    reopened = ProfileStore(tmp_path)
    assert reopened.boot("resume").stem == first
    state = reopened.snapshot()
    assert (state["active"], state["failed"], state["pending"]) == (first, second, None)
    reopened.remove(second)
    assert reopened.snapshot()["profiles"] == [{"id": first, "name": "First"}]


@pytest.mark.parametrize(
    "invalid", [b"devices: [", b"devices: {}", b"\xff", b" " * (MAX_BYTES + 1)]
)
def test_invalid_profile_not_saved(tmp_path: Path, invalid: bytes) -> None:
    """Rejected uploads cannot replace the startup selection or leave a partial entry."""
    store = ProfileStore(tmp_path)
    with pytest.raises(ConfigError):
        store.add("Rejected", invalid)
    assert store.snapshot() == {"profiles": [], "active": DEFAULT, "pending": None, "failed": None}


def test_aliases_and_selected_preflight(tmp_path: Path) -> None:
    """Normal YAML aliases work both on upload and during the dev launcher preflight."""
    store = ProfileStore(tmp_path)
    assert not store.validate_active()
    raw = b"""newswitch_version: v1.0.2
devices:
  first: &lens {type: objective, magnification: 20, na: 0.4, wd: 2}
  second: *lens
"""
    store.select(store.add("Two lenses", raw))
    assert store.boot("try").read_bytes() == raw
    store.confirm()
    assert store.validate_active()
    with pytest.raises(ConfigError, match="recursive"):
        store.add("Recursive", b"devices: &loop [*loop]")


@contextmanager
def virtual_backend(root: Path, port: int) -> Iterator[httpx.Client]:
    """Run the actual launcher with temporary accounts, configs and agent history."""
    with (root / "worker-output.log").open("a") as log:
        process = subprocess.Popen(
            [
                sys.executable,
                str(BACKEND / "main.py"),
                "--mode",
                "virtual",
                "--config",
                str(root / "startup.yaml"),
                "--host",
                "127.0.0.1",
                "--port",
                str(port),
            ],
            cwd=root,
            env={
                **os.environ,
                "NEWSWITCH_PROFILES_DIR": str(root / "profiles"),
                "NEWSWITCH_AUTH_DB": str(root / "auth.db"),
            },
            stdout=log,
            stderr=subprocess.STDOUT,
        )
        try:
            with httpx.Client(base_url=f"http://127.0.0.1:{port}", trust_env=False) as client:
                yield client
        finally:
            process.terminate()
            try:
                process.wait(timeout=15)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
                raise


def wait_ready(client: httpx.Client, active: str, failed: str | None = None) -> None:
    """Wait for the requested selection to have a running microscope agent."""
    limit = time.monotonic() + 60
    while time.monotonic() < limit:
        try:
            response = client.get("/profiles")
            response.raise_for_status()
            state = response.json()
            if state["ready"] and (state["active"], state["pending"], state["failed"]) == (
                active,
                None,
                failed,
            ):
                return
        except httpx.TransportError:
            pass
        time.sleep(0.2)
    pytest.fail(f"Profile {active} did not become ready (failed={failed})")


@pytest.mark.integration
def test_worker_rollback_and_cold_start(tmp_path: Path) -> None:
    """A failed candidate restores the same session and confirmed YAML across restarts."""
    accounts = UserStore(tmp_path / "auth.db")
    admin = accounts.create_user("test-admin", "test-password", Role.ADMIN)
    accounts.create_user("operator", "test-password", Role.OPERATOR)
    header = {"Authorization": "Bearer " + accounts.create_session(admin.username)}
    operator = {"Authorization": "Bearer " + accounts.create_session("operator")}
    startup = tmp_path / "startup.yaml"
    startup.write_bytes(YAML)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    with virtual_backend(tmp_path, port) as client:
        client.headers.update(header)
        wait_ready(client, DEFAULT)
        assert (
            client.post("/profiles?filename=test.yaml", content=YAML, headers=operator).status_code
            == 403
        )
        assert client.post("/profiles?filename=test.yaml", content=b"bad").status_code == 422
        assert (
            client.post("/profiles?filename=test.yaml", content=b" " * (MAX_BYTES + 1)).status_code
            == 413
        )
        response = client.post("/profiles?filename=test.yaml", content=YAML)
        assert response.status_code == 201
        candidate = response.json()["id"]
        assert client.post(f"/profiles/{candidate}/activate").status_code == 202
        wait_ready(client, candidate)
        # Reproduce a site startup YAML becoming unusable after the successful switch.
        startup.write_text("invalid YAML: [")
        assert client.post("/profiles/default/activate").status_code == 202
        wait_ready(client, candidate, failed=DEFAULT)
        assert client.delete(f"/profiles/{candidate}").status_code == 409
    with virtual_backend(tmp_path, port) as client:
        client.headers.update(header)
        wait_ready(client, candidate, failed=DEFAULT)
