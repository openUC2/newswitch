"""How newswitch runs: the ``settings`` section of the instrument it runs on.

``NEWSWITCH_CONFIG`` names the instrument: ``configs/<name>/microscope.yml`` from the repository's
root, its folder, or just ``<name>`` (`description_path`). There is no other file: everything about the
microscope, how it runs included, is read from its description, and only ever read. What changes
while it runs lives in its states.

`Run` holds them, as the app context of the registry (`newswitch.microscope.run`).
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import TYPE_CHECKING

from pydantic import BaseModel, ConfigDict, field_validator

if TYPE_CHECKING:
    from newswitch.instrument.spec import Instrument

#: Where relative paths start.
BACKEND_DIR = Path(__file__).parent.parent
#: The instruments, a folder each, beside ``backend/`` at the repository's root.
CONFIGS_DIR = BACKEND_DIR.parent / "configs"
#: Names the instrument newswitch runs on.
CONFIG_ENV_VAR = "NEWSWITCH_CONFIG"


class Settings(BaseModel):
    """The ``settings`` section of a description; every key but `instrument` must be there."""

    # a misspelled key is an error, not ignored
    model_config = ConfigDict(extra="forbid")

    db_path: str
    """SQLite file of the arkitekt agent (state history, journal); relative to the working
    directory."""
    image_dir: Path
    """Folder the file IO writes into (`services.io.LocalFileIOManager`)."""
    cache_dir: Path
    """Folder acquired frames are cached in (`services.cache.LocalCacheManager`); cleared
    when the microscope starts."""
    calibration_dir: Path
    """Folder the calibration store is kept in (`newswitch.calibration.store`): what was measured
    of this copy of the microscope, one file per microscope (``<name>.yml``), applied at every
    start while the design is the one it was measured on. Kept: never cleared."""
    camera_recording_dir: Path | None
    """Folder the cameras record into (see `drivers.uc2.uc2_detector`). null: the default of
    uc2_cam_py (``~/UC2_recordings``)."""

    instrument: Path | None = None
    """The description these come from, set by `load_settings`. None: no devices, the core only."""
    test_pattern: bool = False
    """Whether each camera's stream sends the time it sends instead of its frames: to test the
    network, not the camera (`infra.streaming.test_pattern`). No description states it: a run
    asks for it (``just debug-stream``)."""

    @field_validator("instrument")
    @classmethod
    def _in_the_repository(cls, path: Path | None) -> Path | None:
        return None if path is None else description_path(path)

    @field_validator("camera_recording_dir", "image_dir", "cache_dir", "calibration_dir")
    @classmethod
    def _relative_to_backend(cls, path: Path | None) -> Path | None:
        if path is None or path.root:  # absolute; on Windows also rooted, on the drive it runs from
            return path
        return BACKEND_DIR / path


def description_path(named: str | Path) -> Path:
    """Where the instrument `named` is: an absolute path as it is, a name in `CONFIGS_DIR`
    (``johannes-frame``), or a path from the repository's root (``configs/johannes-frame``).
    Wherever it is run from."""
    path = Path(named).expanduser()
    if path.is_absolute():
        return path
    in_configs = CONFIGS_DIR / path
    return in_configs if in_configs.exists() else CONFIGS_DIR.parent / path


def load_settings(named: str | None = None) -> Settings:
    """The ``settings`` of the instrument `named` (default: ``$NEWSWITCH_CONFIG``).

    Raises:
        SpecError: None is named, or what is named is no valid description.
    """
    # TODO: no local imports
    from newswitch.instrument import spec
    from newswitch.instrument.errors import SpecError

    named = named if named is not None else os.environ.get(CONFIG_ENV_VAR)
    if not named:
        raise SpecError(
            f"{CONFIG_ENV_VAR} names no instrument: set it to configs/<name>/microscope.yml"
        )
    path = description_path(named)
    return spec.load(path).settings.model_copy(update={"instrument": path})  # TODO: this is weird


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


def load_devices(config: Settings) -> Instrument:
    """The instrument `config` came from: every run is of one.

    Raises:
        SpecError: `config` came from none.
    """
    from newswitch.instrument import spec
    from newswitch.instrument.errors import SpecError

    if config.instrument is None:
        raise SpecError(
            f"the settings name no instrument: set {CONFIG_ENV_VAR} to configs/<name>/microscope.yml"
        )
    return spec.load(config.instrument)
