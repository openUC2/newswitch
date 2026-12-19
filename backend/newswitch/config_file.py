"""Reading a configuration file: YAML with a fixed set of keys, every problem named.

What `newswitch.general_config` and `newswitch.user_config` share. The microscope's description is
read by `newswitch.instrument.spec`.
"""

from __future__ import annotations

from pathlib import Path
from typing import Annotated, TypeVar

import yaml
from pydantic import AfterValidator, BaseModel, ValidationError

from newswitch.paths import BACKEND_DIR


class ConfigError(ValueError):
    """A configuration file is missing, or is not what it must be."""


def _from_backend(path: Path) -> Path:
    path = path.expanduser()
    if path.root:  # absolute; on Windows also rooted, on the drive it runs from
        return path
    return BACKEND_DIR / path


#: A path as a configuration states it: from ``backend/`` when relative, ``~`` the home folder.
FromBackend = Annotated[Path, AfterValidator(_from_backend)]


Model = TypeVar("Model", bound=BaseModel)


def read_config(path: Path, model: type[Model]) -> Model:
    """The file at `path`, as `model` validates it.

    Raises:
        ConfigError: The file is missing or unreadable, or a key is missing, unknown or of the
            wrong value; the message names the file and every such key.
    """
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise ConfigError(f"{path} cannot be read ({exc}); the backend needs it") from exc
    except yaml.YAMLError as exc:
        raise ConfigError(f"{path} is no valid YAML: {exc}") from exc
    try:
        return model.model_validate(data if data is not None else {})
    except ValidationError as exc:
        problems = "; ".join(
            f"{'.'.join(str(part) for part in error['loc']) or '(top level)'}: {error['msg']}"
            for error in exc.errors()
        )
        raise ConfigError(f"{path}: {problems}") from exc
