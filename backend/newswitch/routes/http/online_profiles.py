"""Access the account service on behalf of a linked Newswitch session."""

from dataclasses import dataclass, field
import json
import os
from uuid import UUID

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool

from newswitch.auth import bearer_token
from newswitch.profile_upload import Name, RenameProfile, uploaded_yaml
from newswitch.profiles import ProfileStore
from newswitch.routes.http.oidc import _valid_url
from newswitch.routes.http.profiles import store as local_library
from newswitch.routes.http.users import get_current_user, get_user_store, require_admin
from newswitch.users import User, UserStore

router = APIRouter(prefix="/online-profiles", tags=["Account profiles"])


def service_url() -> str | None:
    """Only send bearer credentials to the configured HTTPS service or local development host."""
    url = os.getenv("NEWSWITCH_PROFILE_SERVICE_URL", "").strip().rstrip("/")
    if url and not _valid_url(url):
        raise ValueError("NEWSWITCH_PROFILE_SERVICE_URL must be HTTPS or HTTP on loopback")
    return url or None


@dataclass(frozen=True)
class AccountService:
    """The configured service and one user's short-lived authorization."""

    url: str
    issuer: str
    subject: str
    token: str = field(repr=False)

    async def call(self, method: str, path: str = "", **kwargs: object) -> httpx.Response:
        """Map cloud outages and expired grants without ending the local session."""
        try:
            async with httpx.AsyncClient(timeout=8) as client:
                response = await client.request(
                    method,
                    self.url + "/profiles" + path,
                    headers={"Authorization": f"Bearer {self.token}"},
                    **kwargs,
                )
        except httpx.RequestError as exc:
            raise HTTPException(503, "Online profile service unavailable") from exc
        if response.status_code == 401:
            raise HTTPException(412, "Reconnect your openUC2 account")
        if response.status_code in (403, 404, 409, 413, 422):
            try:
                detail = response.json()["detail"]
            except (ValueError, KeyError, TypeError):
                detail = "Online profile request failed"
            raise HTTPException(response.status_code, detail)
        if not response.is_success:
            raise HTTPException(503, "Online profile service unavailable")
        return response


@router.get("/status")
def status(
    request: Request,
    user: User = Depends(get_current_user),
    accounts: UserStore = Depends(get_user_store),
) -> dict:
    """Local-only discovery keeps the offline library independent of cloud availability."""
    config = request.app.state.oidc_config
    enabled = bool(config and request.app.state.profile_service_url)
    token = bearer_token(request.headers.get("authorization"))
    linked = enabled and user.id in accounts.oidc_linked_user_ids(config.issuer)
    return {
        "enabled": enabled,
        "linked": linked,
        "authorized": bool(linked and accounts.profile_grant(token, config.issuer)),
    }


def account_service(
    request: Request,
    user: User = Depends(get_current_user),
    accounts: UserStore = Depends(get_user_store),
) -> AccountService:
    """Resolve the current instrument session to its linked account's live grant."""
    config = request.app.state.oidc_config
    url = request.app.state.profile_service_url
    if not url or not config:
        raise HTTPException(404, "Online profiles are disabled")
    token = bearer_token(request.headers.get("authorization"))
    grant = accounts.profile_grant(token, config.issuer)
    if not grant:
        raise HTTPException(412, "Connect your linked openUC2 account")
    return AccountService(url, config.issuer, grant[0], grant[1])


class ProfileInfo(BaseModel):
    """Metadata for one immutable upload."""

    id: UUID
    name: Name


class Download(BaseModel):
    """Original YAML accompanied by its current display name."""

    name: Name
    yaml_text: str


@router.get("", response_model=list[ProfileInfo])
async def list_profiles(service: AccountService = Depends(account_service)) -> list:
    """List the current account's uploads."""
    return (await service.call("GET")).json()


@router.post("", status_code=201, response_model=ProfileInfo)
async def upload_profile(
    service: AccountService = Depends(account_service),
    file: tuple[str, bytes] = Depends(uploaded_yaml),
) -> dict:
    """Upload a device configuration to the user's account."""
    name, raw = file
    return (await service.call("POST", params={"filename": name + ".yaml"}, content=raw)).json()


@router.get("/{profile}/yaml")
async def preview_yaml(profile: UUID, service: AccountService = Depends(account_service)) -> dict:
    """Read the account's original YAML without importing it."""
    return {"yaml": (await service.call("GET", f"/{profile}")).json()["yaml"]}


@router.patch("/{profile}", status_code=204)
async def rename_profile(
    profile: UUID, body: RenameProfile, service: AccountService = Depends(account_service)
) -> None:
    """Rename only the online copy."""
    await service.call("PATCH", f"/{profile}", json=body.model_dump())


@router.delete("/{profile}", status_code=204)
async def delete_profile(profile: UUID, service: AccountService = Depends(account_service)) -> None:
    """Delete only the online copy."""
    await service.call("DELETE", f"/{profile}")


@router.post("/{profile}/download", dependencies=[Depends(require_admin)])
async def download_profile(
    profile: UUID,
    service: AccountService = Depends(account_service),
    local: ProfileStore = Depends(local_library),
) -> dict:
    """Validate and retain an independent local copy without activating it."""
    remote = (await service.call("GET", f"/{profile}")).json()
    try:
        document = Download(name=remote["name"], yaml_text=remote["yaml"])
        local_id = await run_in_threadpool(
            local.import_online,
            json.dumps([service.url, service.issuer, service.subject]),
            str(profile),
            document.name,
            document.yaml_text.encode(),
        )
    except (ValueError, KeyError, TypeError) as exc:
        raise HTTPException(422, "Invalid remote microscope profile") from exc
    return {"id": local_id}
