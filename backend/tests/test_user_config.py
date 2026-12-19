"""Tests of ``configs/users/<name>.yaml``: where one user's files go, and whose a run is."""

from __future__ import annotations

from pathlib import Path

import pytest

from newswitch import user_config
from newswitch.config_file import ConfigError
from newswitch.general_config import load_general_config
from newswitch.paths import BACKEND_DIR, GENERAL_CONFIG_FILE
from newswitch.user_config import USER_ENV_VAR, load_user_config, user_names


@pytest.fixture
def users(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A folder with two users, in place of the committed one."""
    folder = tmp_path / "users"
    folder.mkdir()
    (folder / "ada.yaml").write_text("image_dir: ~/ada\ncamera_recording_dir: null\n")
    (folder / "grace.yaml").write_text("image_dir: data/grace\ncamera_recording_dir: /rec\n")
    monkeypatch.setattr(user_config, "USERS_DIR", folder)
    return folder


def test_the_committed_default_user_is_there() -> None:
    """The one the committed general configuration names, so a fresh clone starts."""
    default = load_general_config(GENERAL_CONFIG_FILE).default_user
    assert default in user_names()
    load_user_config(default)


def test_without_a_name_it_is_the_default_user(
    users: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Unset, or empty as docker compose passes it on."""
    assert load_user_config("ada").image_dir == Path.home() / "ada"
    monkeypatch.setenv(USER_ENV_VAR, "")
    assert load_user_config("ada").image_dir == Path.home() / "ada"


def test_the_environment_names_the_user(users: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """It wins over the default; relative folders start at backend/."""
    monkeypatch.setenv(USER_ENV_VAR, "grace")
    grace = load_user_config("ada")
    assert grace.image_dir == BACKEND_DIR / "data" / "grace"
    assert grace.camera_recording_dir == Path("/rec")


def test_no_recording_folder_can_be_stated(users: Path) -> None:
    """null is stated: uc2_cam_py's own default."""
    assert load_user_config("ada").camera_recording_dir is None


@pytest.mark.parametrize("named", ["nobody", "../users/ada", "ada.yaml", "Ada"])
def test_an_unknown_user_is_refused_with_those_there_are(
    users: Path, monkeypatch: pytest.MonkeyPatch, named: str
) -> None:
    """A name, not a path; what to write instead is in the message."""
    monkeypatch.setenv(USER_ENV_VAR, named)
    with pytest.raises(ConfigError, match="there are: ada, grace"):
        load_user_config("ada")


@pytest.mark.parametrize(
    ("text", "finding"),
    [
        ("image_dir: images\n", "camera_recording_dir"),  # missing
        ("image_dir: a\ncamera_recording_dir: b\nimage_dri: c\n", "image_dri"),  # unknown
    ],
)
def test_every_key_must_be_there_and_none_other(users: Path, text: str, finding: str) -> None:
    """The message names the file and the key."""
    (users / "ada.yaml").write_text(text)
    with pytest.raises(ConfigError, match=f"ada.yaml.*{finding}"):
        load_user_config("ada")
