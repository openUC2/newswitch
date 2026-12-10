"""Shared HTTP inputs for device and account profile libraries."""

from pathlib import Path
from typing import Annotated
from fastapi import HTTPException, Query, Request
from pydantic import BaseModel, StringConstraints
from newswitch.profiles import MAX_BYTES

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]


class RenameProfile(BaseModel):
    """New display name for an existing profile."""

    name: Name


async def uploaded_yaml(
    request: Request, filename: Annotated[str, Query(max_length=125)]
) -> tuple[str, bytes]:
    """Read one bounded YAML document with its original display name."""
    path = Path(filename)
    if (
        path.name != filename
        or path.suffix.lower() not in (".yaml", ".yml")
        or len(path.stem) > 120
        or not path.stem.strip()
    ):
        raise HTTPException(422, "Choose a .yaml or .yml file with a name")
    raw = bytearray()
    async for chunk in request.stream():
        if len(raw) + len(chunk) > MAX_BYTES:
            raise HTTPException(413, "Maximum profile size is 1 MiB")
        raw.extend(chunk)
    return path.stem.strip(), bytes(raw)
