"""What belongs to one user, whatever the microscope: ``configs/users/<name>.yaml``.

Where the user's images and recordings go. The user is chosen when newswitch starts:
``NEWSWITCH_USER`` names one, and without it the run is for the ``default_user`` of the general
configuration (`newswitch.general_config`). Every key must be there, and an unknown one is an error.

These are no accounts: who may log in to the FastAPI server is `newswitch.infra.accounts`.
"""

from __future__ import annotations

import os

from pydantic import BaseModel, ConfigDict

from newswitch.config_file import ConfigError, FromBackend, read_config

# read at the time `load_user_config` is called, so tests can point it elsewhere
from newswitch.paths import USERS_DIR

#: Names the user a run is for; unset or empty: the general configuration's ``default_user``.
USER_ENV_VAR = "NEWSWITCH_USER"


class UserConfig(BaseModel):
    """``<name>.yaml``: every key must be there, and none other."""

    model_config = ConfigDict(extra="forbid")

    image_dir: FromBackend
    """Folder the file IO writes into (`services.io.LocalFileIOManager`)."""
    camera_recording_dir: FromBackend | None
    """Folder the cameras record into (see `drivers.uc2.uc2_detector`). null: the default of
    uc2_cam_py (``~/UC2_recordings``)."""


def user_names() -> list[str]:
    """Every user there is a file of."""
    return sorted(path.stem for path in USERS_DIR.glob("*.yaml"))


def load_user_config(default_user: str) -> UserConfig:
    """What the user ``$NEWSWITCH_USER`` names has configured (unset: `default_user`).

    Raises:
        ConfigError: There is no such user, and the message lists those there are; or the file is
            not what it must be.
    """
    named = os.environ.get(USER_ENV_VAR) or default_user
    known = user_names()
    if named not in known:
        raise ConfigError(
            f"no user {named!r} in {USERS_DIR} (there are: {', '.join(known) or 'none'}); "
            f"{USER_ENV_VAR} names the user, else default_user of the general configuration"
        )
    return read_config(USERS_DIR / f"{named}.yaml", UserConfig)
