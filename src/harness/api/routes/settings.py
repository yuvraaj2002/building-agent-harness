"""Local user settings endpoints."""

from fastapi import APIRouter, HTTPException, Request

from harness.api.local import require_local_settings_write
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
    require_local_settings_write(request)
    try:
        SettingsStore().save(body)
    except SettingsError as exc:
        raise HTTPException(500, detail=str(exc)) from exc
    return body
