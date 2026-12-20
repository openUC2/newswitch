"""What holds whatever the microscope and whoever the user: ``configs/general/config.yaml``.

How the backend logs (`newswitch.logging_setup`), whether the cameras show a debug window
(`newswitch.microscope.parts.build_detector_manager`), whether the frontend warns of a stage that was
not homed (`newswitch.managers.services.values`), where the backend keeps files of its own (the
agent's database, the cache, what was calibrated) and which user it runs for unless told otherwise.
What belongs to one user is in `newswitch.user_config`, what belongs to one microscope in its
description (`newswitch.instrument.spec`). Every key must be there, and an unknown one is an error,
so a misspelled key is not quietly ignored.

`load_general_config` reads it: for logging through `newswitch.logging_setup.setup_logging`, for a
run through `newswitch.settings.load_settings`.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, StrictBool, field_validator

from newswitch.config_file import FromBackend, read_config
from newswitch.logging_setup import LogLevel

# read at the time `load_general_config` is called, so tests can point it elsewhere
from newswitch.paths import GENERAL_CONFIG_FILE


class GeneralConfig(BaseModel):
    """``config.yaml``: every key must be there, and none other."""

    model_config = ConfigDict(extra="forbid")

    log_to_terminal: LogLevel
    """Lowest level of the log records written to the terminal (stderr)."""
    log_to_file: LogLevel
    """Lowest level of the log records written to `log_file_path`."""
    log_file_path: FromBackend | None
    """The log file, relative to ``backend/``. null or empty: ``backend/backend.log``, with a
    warning in it."""
    camera_debug_window: StrictBool
    """Show every real camera's newest image in a window of uc2_cam_py (debugging without the
    frontend); the cameras then acquire from startup on. Simulated cameras show none."""
    not_homed_warning_in_frontend: StrictBool
    """Publish which moves are not homed yet (`MoveState.not_homed`), which the frontend warns of. The
    log does, whatever this is."""
    db_path: str
    """SQLite file of the arkitekt agent (state history, journal); relative to the working
    directory."""
    cache_dir: FromBackend
    """Folder acquired frames are cached in (`services.cache.LocalCacheManager`); cleared when the
    microscope starts."""
    calibration_dir: FromBackend
    """Folder the calibration store is kept in (`newswitch.calibration.store`), one file per
    microscope: what was measured of it is the same for every user. Kept: never cleared."""
    default_user: str
    """The user a run is for when ``NEWSWITCH_USER`` names none (`newswitch.user_config`)."""

    @field_validator("log_file_path", mode="before")
    @classmethod
    def _blank_is_none(cls, value: Any) -> Any:  # noqa: ANN401 - raw input of any shape
        return None if isinstance(value, str) and not value.strip() else value


def load_general_config(path: Path | None = None) -> GeneralConfig:
    """Read `path` (default: `GENERAL_CONFIG_FILE`).

    Raises:
        ConfigError: The file is missing or is not what it must be; the message names the file
            and every key that is wrong.
    """
    return read_config(GENERAL_CONFIG_FILE if path is None else path, GeneralConfig)
