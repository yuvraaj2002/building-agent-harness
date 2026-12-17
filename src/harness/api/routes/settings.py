"""Local user settings endpoints."""

from fastapi import APIRouter, HTTPException, Request

from harness.api.local import LOCAL_UI_ORIGINS, is_loopback
from harness.settings import HarnessSettings, SettingsError, SettingsStore

router = APIRouter(prefix="/settings", tags=["settings"])


@router.get("", response_model=HarnessSettings)
def get_settings() -> HarnessSettings:
    try:
        return SettingsStore().load()
    except SettingsError as exc:
        raise HTTPException(500, detail=str(exc)) from exc


@router.put("", response_model=HarnessSettings)
def update_settings(body: HarnessSettings, request: Request) -> HarnessSettings:
    origin = request.headers.get("origin")
    same_origin = f"{request.url.scheme}://{request.url.netloc}"
    if (
        not is_loopback(request.url.hostname)
        or request.client is None
        or not is_loopback(request.client.host)
        or (origin is not None and origin not in (*LOCAL_UI_ORIGINS, same_origin))
    ):
        raise HTTPException(403, "Settings can only be changed from the local harness.")
    try:
        SettingsStore().save(body)
    except SettingsError as exc:
        raise HTTPException(500, detail=str(exc)) from exc
    return body
