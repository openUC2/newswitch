"""Tests for serving the built frontend from the backend (container image).

The bundle must be reachable before anyone logs in, while the API next to it stays gated,
and reloading the page on a route of the React router must still get the app.
"""

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from optismall.twin.parts import twin_parts
from starlette.websockets import WebSocketDisconnect

from main_fastapi import create_app
from newswitch.infra.accounts.auth import UserStoreAuthenticator
from newswitch.infra.accounts.store import UserStore
from newswitch.infra.http.frontend import FRONTEND_DIR_ENV_VAR
from newswitch.instrument import spec
from tests.conftest import CAM_TEST, run_settings

INDEX = "<!doctype html><title>newswitch</title>"
ASSET = "console.log('newswitch');"


@pytest.fixture
def dist_dir(tmp_path: Path) -> Path:
    """A minimal built frontend: index.html plus one asset."""
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text(INDEX)
    (dist / "assets" / "index.js").write_text(ASSET)
    return dist


def gated_app_client(tmp_path: Path, frontend_dir: Path | None) -> TestClient:
    """A client of the app with a real (empty) account store, so the gate is exercised."""
    settings = run_settings(tmp_path, instrument=CAM_TEST)
    app = create_app(
        settings,
        authenticator=UserStoreAuthenticator(UserStore(tmp_path / "auth.db")),
        parts=twin_parts(spec.load(settings.instrument), "everything"),
        frontend_dir=frontend_dir,
    )
    return TestClient(app)


@pytest.fixture
def client(tmp_path: Path, dist_dir: Path) -> Iterator[TestClient]:
    """A client of the app that serves `dist_dir`; it never sends credentials."""
    with gated_app_client(tmp_path, dist_dir) as test_client:
        yield test_client


def test_index_is_served_without_a_token(client: TestClient) -> None:
    """The app's entry page needs no login: the login page is part of it."""
    response = client.get("/newswitch/")
    assert response.status_code == 200
    assert response.text == INDEX


def test_root_redirects_to_the_frontend(client: TestClient) -> None:
    """The bare host name leads to the frontend."""
    response = client.get("/", follow_redirects=False)
    assert response.status_code in (302, 307)
    assert response.headers["location"] == "/newswitch/"


def test_assets_are_served(client: TestClient) -> None:
    """The bundle's files come as they are."""
    response = client.get("/newswitch/assets/index.js")
    assert response.status_code == 200
    assert response.text == ASSET


def test_router_paths_fall_back_to_the_index(client: TestClient) -> None:
    """A reload on a route of the React router still gets the app."""
    for path in ("/newswitch/login", "/newswitch/users", "/newswitch/replay/abc"):
        response = client.get(path)
        assert response.status_code == 200, path
        assert response.text == INDEX


def test_missing_assets_stay_404(client: TestClient) -> None:
    """A path that names a file is not answered with the index."""
    assert client.get("/newswitch/assets/missing.js").status_code == 404


def test_api_stays_gated(client: TestClient) -> None:
    """Serving the frontend opens no API route."""
    assert client.get("/auth/me").status_code == 401
    assert client.get("/health").status_code == 200


def test_api_answers_below_the_frontend_path(client: TestClient) -> None:
    """The bundle reaches the API under /newswitch/api, also behind a reverse proxy."""
    response = client.get("/newswitch/api/health")
    assert response.json() == {"status": "ok"}


def test_api_below_the_frontend_path_stays_gated(client: TestClient) -> None:
    """/newswitch/* is public, /newswitch/api/* is not: same gate as without the prefix."""
    for path in ("/auth/me", "/states", "/cache/x/y", "/files/x"):
        assert client.get(path).status_code == 401, path
        assert client.get(f"/newswitch/api{path}").status_code == 401, path


def test_websockets_answer_below_the_frontend_path(client: TestClient) -> None:
    """The live streams too: without a token they accept, then close as unauthorized."""
    with client.websocket_connect("/newswitch/api/stream/frames/1") as socket:
        socket.send_json({})
        with pytest.raises(WebSocketDisconnect) as closed:
            socket.receive_bytes()
    assert closed.value.code == 1008


def test_no_frontend_without_a_folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Without a folder (argument or environment) nothing is served under /newswitch/."""
    monkeypatch.delenv(FRONTEND_DIR_ENV_VAR, raising=False)
    with gated_app_client(tmp_path, None) as client:
        assert client.get("/newswitch/").status_code == 404


def test_folder_from_the_environment(
    tmp_path: Path, dist_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The container image names the folder through the environment."""
    monkeypatch.setenv(FRONTEND_DIR_ENV_VAR, str(dist_dir))
    with gated_app_client(tmp_path, None) as client:
        assert client.get("/newswitch/").text == INDEX


def test_a_folder_without_index_fails_at_startup(tmp_path: Path) -> None:
    """A wrong path in a deployment fails loudly instead of serving an empty page."""
    with pytest.raises(FileNotFoundError, match="index.html"):
        gated_app_client(tmp_path, tmp_path / "nowhere")
