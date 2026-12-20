"""Tests of ``configs/general/config.yaml``, what holds whatever the microscope and the user."""

from __future__ import annotations

from pathlib import Path

import pytest

from newswitch.config_file import ConfigError
from newswitch.general_config import load_general_config
from newswitch.paths import BACKEND_DIR, GENERAL_CONFIG_FILE

VALID = """\
log_to_terminal: warn
log_to_file: debug
log_file_path: backend.log
camera_debug_window: false
not_homed_warning_in_frontend: true
db_path: agent.db
cache_dir: /tmp/cache
calibration_dir: data/calibration
default_user: default
"""
KEYS = [line.split(":")[0] for line in VALID.splitlines()]


def _write(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "config.yaml"
    path.write_text(text, encoding="utf-8")
    return path


def test_the_committed_file_loads() -> None:
    """It is valid, its log file is in backend/, and no camera shows a window."""
    # the committed file itself: the fixture `log_dir` points `general_config` at a copy
    config = load_general_config(GENERAL_CONFIG_FILE)
    assert config.log_to_terminal == "warn"
    assert config.log_to_file == "debug"
    assert config.log_file_path == BACKEND_DIR / "backend.log"
    assert config.camera_debug_window is False
    assert config.default_user == "default"


def test_load_reads_the_configured_file(log_dir: Path) -> None:
    """Without an argument, `GENERAL_CONFIG_FILE` is read (in tests: the copy with the test's
    folder)."""
    assert load_general_config().log_file_path == log_dir / "backend.log"


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("logs/newswitch.log", BACKEND_DIR / "logs" / "newswitch.log"),
        ("/var/log/newswitch.log", Path("/var/log/newswitch.log")),
        ("~/newswitch.log", Path.home() / "newswitch.log"),
        ("null", None),
        ("''", None),
    ],
)
def test_log_file_path_is_relative_to_backend(
    tmp_path: Path, value: str, expected: Path | None
) -> None:
    """A relative path starts at backend/, an absolute one stays, an empty one is none."""
    text = VALID.replace("log_file_path: backend.log", f"log_file_path: {value}")
    assert load_general_config(_write(tmp_path, text)).log_file_path == expected


def test_folders_are_relative_to_backend(tmp_path: Path) -> None:
    """Whatever folder newswitch is started in; an absolute one is kept."""
    config = load_general_config(_write(tmp_path, VALID))
    assert config.calibration_dir == BACKEND_DIR / "data" / "calibration"
    assert config.cache_dir == Path("/tmp/cache")


def test_an_unknown_key_is_refused(tmp_path: Path) -> None:
    """A misspelled key, or one that is the user's, is an error that names it, not ignored."""
    with pytest.raises(ConfigError, match="image_dir"):
        load_general_config(_write(tmp_path, VALID + "image_dir: images\n"))


@pytest.mark.parametrize("key", KEYS)
def test_a_missing_key_is_refused(tmp_path: Path, key: str) -> None:
    """Every key must be there."""
    text = "".join(line + "\n" for line in VALID.splitlines() if not line.startswith(f"{key}:"))
    with pytest.raises(ConfigError, match=key):
        load_general_config(_write(tmp_path, text))


def test_a_flag_is_a_flag(tmp_path: Path) -> None:
    """``"yes"`` is no way to say true."""
    text = VALID.replace("camera_debug_window: false", 'camera_debug_window: "yes"')
    with pytest.raises(ConfigError, match="camera_debug_window"):
        load_general_config(_write(tmp_path, text))


def test_an_unknown_level_is_refused(tmp_path: Path) -> None:
    """Only fatal, error, warn, info, debug and none are levels."""
    with pytest.raises(ConfigError, match="log_to_terminal"):
        load_general_config(_write(tmp_path, VALID.replace("warn", "verbose")))


def test_an_empty_file_names_every_key(tmp_path: Path) -> None:
    """An empty file lacks every key, and says so."""
    with pytest.raises(ConfigError) as raised:
        load_general_config(_write(tmp_path, ""))
    for key in KEYS:
        assert key in str(raised.value)


def test_a_missing_file_is_named(tmp_path: Path) -> None:
    """Without the file nothing starts, and the error says which file."""
    with pytest.raises(ConfigError, match="nowhere"):
        load_general_config(tmp_path / "nowhere" / "config.yaml")
