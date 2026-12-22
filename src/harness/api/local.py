"""Loopback addresses and browser origins for the local harness."""

from ipaddress import ip_address

from fastapi import HTTPException, Request

LOCAL_UI_ORIGINS = (
    "http://127.0.0.1:5173",
    "http://localhost:5173",
    "tauri://localhost",
    "http://tauri.localhost",
)


def is_loopback(host: str | None) -> bool:
    if host == "localhost":
        return True
    try:
        return host is not None and ip_address(host).is_loopback
    except ValueError:
        return False


def require_local_settings_write(request: Request) -> None:
    """Reject settings writes from non-loopback hosts, peers, or browser origins."""
    origin = request.headers.get("origin")
    same_origin = f"{request.url.scheme}://{request.url.netloc}"
    if (
        not is_loopback(request.url.hostname)
        or request.client is None
        or not is_loopback(request.client.host)
        or (origin is not None and origin not in (*LOCAL_UI_ORIGINS, same_origin))
    ):
        raise HTTPException(403, "Settings can only be changed from the local harness.")
