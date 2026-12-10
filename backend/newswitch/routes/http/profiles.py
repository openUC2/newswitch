"""Admin endpoints for this microscope's offline profile library."""

from typing import Annotated
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, StringConstraints
from starlette.concurrency import run_in_threadpool

from newswitch.profiles import MAX_BYTES, ProfileConflict, ProfileStore
from newswitch.routes.http.users import require_admin

router = APIRouter(
    prefix="/profiles", tags=["Microscope profiles"], dependencies=[Depends(require_admin)]
)
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]


class RenameProfile(BaseModel):
    """New display name for an existing profile."""

    name: Name


def store(request: Request) -> ProfileStore:
    """Only enable device-wide changes under the single-worker launcher."""
    library = getattr(request.app.state, "profiles", None)
    if library is None:
        raise HTTPException(503, "Start the backend with python main.py to manage device profiles")
    return library


@router.get("")
def list_profiles(request: Request, library: ProfileStore = Depends(store)) -> dict:
    """Return local profiles and the status of the latest activation."""
    return {**library.snapshot(), "ready": request.app.state.profile_ready}


@router.post("", status_code=201)
async def upload_profile(
    request: Request,
    filename: Annotated[str, Query(max_length=125)],
    library: ProfileStore = Depends(store),
) -> dict:
    """Stream a single bounded YAML file. Upload never schedules a restart."""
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
    try:
        profile = await run_in_threadpool(library.add, path.stem.strip(), bytes(raw))
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    return {"id": profile}


@router.patch("/{profile}", status_code=204)
def rename_profile(
    profile: str, body: RenameProfile, library: ProfileStore = Depends(store)
) -> None:
    """Rename an uploaded profile."""
    try:
        library.rename(profile, body.name)
    except KeyError as exc:
        raise HTTPException(404, "Profile not found") from exc


@router.delete("/{profile}", status_code=204)
def delete_profile(profile: str, library: ProfileStore = Depends(store)) -> None:
    """Delete an inactive profile."""
    try:
        library.remove(profile)
    except ProfileConflict as exc:
        raise HTTPException(409, str(exc)) from exc
    except KeyError as exc:
        raise HTTPException(404, "Profile not found") from exc


@router.post("/{profile}/activate", status_code=202)
async def activate_profile(
    profile: str, request: Request, library: ProfileStore = Depends(store)
) -> dict:
    """Accept the change and let uvicorn drain connections and run the shutdown hooks."""
    if not request.app.state.profile_ready:
        raise HTTPException(409, "Microscope is starting")
    agent = request.app.state.agent
    camera = await agent.aget_revised_state("CameraState")
    if (
        agent.running_assignments
        or camera.data["is_acquiring"]
        or any(
            detector.get("store_image_data") and detector.get("is_recording")
            for detector in camera.data["detectors"]
        )
    ):
        raise HTTPException(
            409, "Finish running tasks and stop camera acquisition before switching"
        )
    try:
        library.select(profile)
    except ProfileConflict as exc:
        raise HTTPException(409, str(exc)) from exc
    except KeyError as exc:
        raise HTTPException(404, "Profile not found") from exc
    request.app.state.restart_for_profile()
    return {"pending": profile}
