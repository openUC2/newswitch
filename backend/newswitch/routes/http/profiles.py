"""Admin endpoints for this microscope's offline profile library."""

from fastapi import APIRouter, Depends, HTTPException, Request
from starlette.concurrency import run_in_threadpool

from newswitch.profile_upload import RenameProfile, uploaded_yaml
from newswitch.profiles import DEFAULT, ProfileConflict, ProfileStore
from newswitch.routes.http.users import require_admin

router = APIRouter(
    prefix="/profiles", tags=["Microscope profiles"], dependencies=[Depends(require_admin)]
)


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
    upload: tuple[str, bytes] = Depends(uploaded_yaml),
    library: ProfileStore = Depends(store),
) -> dict:
    """Stream a single bounded YAML file. Upload never schedules a restart."""
    try:
        profile = await run_in_threadpool(library.add, *upload)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    return {"id": profile}


@router.get("/{profile}/yaml")
def preview_yaml(profile: str, request: Request, library: ProfileStore = Depends(store)) -> dict:
    """Return the original profile or configured startup YAML to a local administrator."""
    if profile == DEFAULT:
        source = request.app.state.startup_config.device_config_source()
        if source is None:
            raise HTTPException(404, "The built-in configuration has no YAML file")
        try:
            return {"yaml": source.read_text(encoding="utf-8")}
        except (OSError, UnicodeError) as exc:
            raise HTTPException(503, "Startup YAML is unavailable") from exc
    try:
        return {"yaml": library.read_yaml(profile)}
    except KeyError as exc:
        raise HTTPException(404, "Profile not found") from exc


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
