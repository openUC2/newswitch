"""How newswitch runs: on which microscope, for which user, with which folders.

Three things say so, each read once when it starts, and only ever read:

- ``NEWSWITCH_CONFIG`` names the microscope: its folder in ``configs/setups``, just ``<name>``, or
  its file there, ``setup.yaml`` or ``microscope.yml`` (`description_path`,
  `newswitch.instrument.devices`);
- ``NEWSWITCH_USER`` names the user, whose images and recordings go where
  ``configs/users/<name>.yaml`` says (`newswitch.user_config`);
- ``configs/general/config.yaml`` holds for all of them (`newswitch.general_config`).

`load_settings` puts them together. What changes while it runs lives in its states. `Run` holds
them, as the app context of the registry (`newswitch.microscope.run`).
"""

from __future__ import annotations

import os
from pathlib import Path

from pydantic import BaseModel, ConfigDict, field_validator

from newswitch.config_file import FromBackend
from newswitch.general_config import load_general_config
from newswitch.instrument import devices
from newswitch.instrument.devices import Devices
from newswitch.instrument.errors import SpecError
from newswitch.paths import BACKEND_DIR, SETUPS_DIR
from newswitch.user_config import load_user_config

#: Names the instrument newswitch runs on.
CONFIG_ENV_VAR = "NEWSWITCH_CONFIG"


class Settings(BaseModel):
    """The settings of one run; every key but `instrument` and `test_pattern` must be there."""

    # a misspelled key is an error, not ignored
    model_config = ConfigDict(extra="forbid")

    db_path: str
    """SQLite file of the arkitekt agent (state history, journal); relative to the working
    directory. From the general configuration."""
    cache_dir: FromBackend
    """Folder acquired frames are cached in (`services.cache.LocalCacheManager`); cleared
    when the microscope starts. From the general configuration."""
    calibration_dir: FromBackend
    """Folder the calibration store is kept in (`newswitch.calibration.store`): what was measured
    of this copy of the microscope, one file per microscope (``<name>.yml``), applied at every
    start while the design is the one it was measured on. Kept: never cleared. From the general
    configuration."""
    image_dir: FromBackend
    """Folder the file IO writes into (`services.io.LocalFileIOManager`). The user's."""
    camera_recording_dir: FromBackend | None
    """Folder the cameras record into (see `drivers.uc2.uc2_detector`). null: the default of
    uc2_cam_py (``~/UC2_recordings``). The user's."""

    instrument: Path | None = None
    """The description of the microscope, set by `load_settings`. None: no devices, the core only."""
    test_pattern: bool = False
    """Whether each camera's stream sends the time it sends instead of its frames: to test the
    network, not the camera (`infra.streaming.test_pattern`). No file states it: a run
    asks for it (``just debug-stream``)."""

    @field_validator("instrument")
    @classmethod
    def _in_the_repository(cls, path: Path | None) -> Path | None:
        return None if path is None else description_path(path)


def description_path(named: str | Path) -> Path:
    """Where the instrument `named` is: an absolute path as it is, a name in `SETUPS_DIR`
    (``johannes-frame``), or a path from the repository's root (``configs/setups/johannes-frame``)
    or from ``backend/`` (``../configs/setups/johannes-frame``). Wherever it is run from."""
    path = Path(named).expanduser()
    if path.is_absolute():
        return path
    from_root = BACKEND_DIR.parent / path
    candidates = (SETUPS_DIR / path, from_root, BACKEND_DIR / path)
    return next((found for found in candidates if found.exists()), from_root)


def load_settings(named: str | None = None) -> Settings:
    """The settings of a run on the instrument `named` (default: ``$NEWSWITCH_CONFIG``), for the
    user ``$NEWSWITCH_USER`` names. The instrument itself is read by `load_devices`.

    Raises:
        SpecError: No instrument is named.
        ConfigError: The general configuration or the user's is missing or not what it must be.
    """
    named = named if named is not None else os.environ.get(CONFIG_ENV_VAR)
    if not named:
        raise SpecError(f"{CONFIG_ENV_VAR} names no instrument: set it to configs/setups/<name>")
    general = load_general_config()
    user = load_user_config(general.default_user)
    return Settings(
        db_path=general.db_path,
        cache_dir=general.cache_dir,
        calibration_dir=general.calibration_dir,
        image_dir=user.image_dir,
        camera_recording_dir=user.camera_recording_dir,
        instrument=description_path(named),
    )


def apart(settings: Settings, name: str) -> Settings:
    """`settings` with files of their own, named `name`: their own agent database, image, cache and
    calibration folders (the cache is cleared on start). So that a run beside the one a
    description is for (its twin, say) disturbs none of that one's, and what it calibrates is never
    taken for that one's."""
    db = Path(settings.db_path)
    return settings.model_copy(
        update={
            "db_path": str(db.with_name(f"{db.stem}.{name}{db.suffix}")),
            "image_dir": settings.image_dir / name,
            "cache_dir": settings.cache_dir / name,
            "calibration_dir": settings.calibration_dir / name,
        }
    )


def load_devices(config: Settings) -> Devices:
    """The instrument `config` names, and what its optics do where its files say: every run is of
    one.

    Raises:
        SpecError: `config` names none, or what it names is no valid description.
    """
    if config.instrument is None:
        raise SpecError(
            f"the settings name no instrument: set {CONFIG_ENV_VAR} to configs/setups/<name>"
        )
    return devices.load(config.instrument)
