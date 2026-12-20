"""Tests for `Settings`: the microscope ``NEWSWITCH_CONFIG`` names, with the folders of the user and
the general configuration."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest
import yaml

from newswitch import general_config, user_config
from newswitch.config_file import ConfigError
from newswitch.instrument import spec
from newswitch.paths import BACKEND_DIR, SETUPS_DIR
from newswitch.settings import CONFIG_ENV_VAR, description_path, load_devices, load_settings
from newswitch.user_config import USER_ENV_VAR

FAKE = SETUPS_DIR / "fake-microscope"


def test_they_come_from_the_general_configuration_and_the_user() -> None:
    """As committed: relative folders below backend/, and the description remembered."""
    settings = load_settings(str(FAKE))
    assert settings.instrument == FAKE
    assert settings.test_pattern is False  # no file states it: a run asks for it
    assert settings.db_path == "arkitekt_agent.db"
    assert settings.cache_dir == Path("/tmp/newswitch/cache")
    assert settings.calibration_dir == BACKEND_DIR / "data" / "calibration"
    assert settings.image_dir == Path("/tmp/newswitch/images")
    assert settings.camera_recording_dir == BACKEND_DIR / "data" / "recordings"


def test_another_user_saves_elsewhere_and_shares_the_rest(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The same microscope for two users: images and recordings are each one's, the calibration
    and the agent's database are the microscope's."""
    for name in ("ada", "grace"):
        mine = {"image_dir": str(tmp_path / name), "camera_recording_dir": None}
        (tmp_path / f"{name}.yaml").write_text(yaml.safe_dump(mine), encoding="utf-8")
    monkeypatch.setattr(user_config, "USERS_DIR", tmp_path)
    monkeypatch.setenv(USER_ENV_VAR, "ada")
    ada = load_settings(str(FAKE))
    monkeypatch.setenv(USER_ENV_VAR, "grace")
    grace = load_settings(str(FAKE))
    assert (ada.image_dir, grace.image_dir) == (tmp_path / "ada", tmp_path / "grace")
    assert ada.model_copy(update={"image_dir": grace.image_dir}) == grace


def test_the_general_configuration_is_read_for_a_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Its folders reach the settings."""
    general = yaml.safe_load(general_config.GENERAL_CONFIG_FILE.read_text(encoding="utf-8"))
    general |= {"cache_dir": str(tmp_path / "cache"), "db_path": "other.db"}
    changed = tmp_path / "config.yaml"
    changed.write_text(yaml.safe_dump(general), encoding="utf-8")
    monkeypatch.setattr(general_config, "GENERAL_CONFIG_FILE", changed)
    settings = load_settings(str(FAKE))
    assert (settings.cache_dir, settings.db_path) == (tmp_path / "cache", "other.db")


def test_a_user_there_is_no_file_of_does_not_start(monkeypatch: pytest.MonkeyPatch) -> None:
    """Rather than saving into someone else's folder."""
    monkeypatch.setenv(USER_ENV_VAR, "nobody")
    with pytest.raises(ConfigError, match="nobody"):
        load_settings(str(FAKE))


def test_the_environment_names_the_instrument(monkeypatch: pytest.MonkeyPatch) -> None:
    """From the repository's root, whatever the working directory."""
    monkeypatch.setenv(CONFIG_ENV_VAR, "configs/setups/cam-test/microscope.yml")
    monkeypatch.chdir("/")
    settings = load_settings()
    assert settings.instrument == SETUPS_DIR / "cam-test" / "microscope.yml"
    assert load_devices(settings).instrument.name == "cam-test"


@pytest.mark.parametrize(
    "named", ["cam-test", "configs/setups/cam-test", "../configs/setups/cam-test"]
)
def test_an_instrument_is_found_by_name_or_path_from_anywhere(
    named: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Whatever folder newswitch is started in."""
    monkeypatch.chdir(tmp_path)
    assert description_path(named).resolve() == SETUPS_DIR / "cam-test"
    assert load_devices(load_settings(named)).instrument.name == "cam-test"


def test_without_a_name_it_does_not_start(monkeypatch: pytest.MonkeyPatch) -> None:
    """There is no default microscope to fall back on."""
    monkeypatch.delenv(CONFIG_ENV_VAR, raising=False)
    with pytest.raises(spec.SpecError, match=CONFIG_ENV_VAR):
        load_settings()


def test_a_missing_file_is_said(tmp_path: Path) -> None:
    """Rather than a traceback about reading it."""
    with pytest.raises(spec.SpecError, match="does not exist"):
        load_devices(load_settings(str(tmp_path / "microscope.yml")))


@pytest.mark.parametrize(
    ("section", "finding"),
    [
        ({"settings": {"db_path": "agent.db"}}, "configs/general/config.yaml"),  # moved there
        ({"simulate": "everything"}, "simulate"),  # its twin is optismall's (``just simulate``)
    ],
)
def test_a_description_says_nothing_of_how_it_is_run(
    tmp_path: Path, section: dict[str, object], finding: str
) -> None:
    """Neither where files go nor what to simulate: it is refused, not ignored."""
    copy = tmp_path / "instrument"
    shutil.copytree(FAKE, copy)
    path = copy / spec.DESCRIPTION
    data = yaml.safe_load(path.read_text(encoding="utf-8")) | section
    path.write_text(yaml.safe_dump(data), encoding="utf-8")
    with pytest.raises(spec.SpecError, match=finding):
        load_devices(load_settings(str(copy)))
