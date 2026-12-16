"""Restrict provider credential routes to local clients and redact validation errors."""

from collections.abc import Awaitable, Callable

from fastapi import HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute

from harness.api.local import LOCAL_UI_ORIGINS, is_loopback


class CredentialRoute(APIRoute):
    def get_route_handler(self) -> Callable[[Request], Awaitable[Response]]:
        handle = super().get_route_handler()

        async def guarded(request: Request) -> Response:
            origin = request.headers.get("origin")
            same_origin = f"{request.url.scheme}://{request.url.netloc}"
            if (
                not is_loopback(request.url.hostname)
                or request.client is None
                or not is_loopback(request.client.host)
                or (origin is not None and origin not in (*LOCAL_UI_ORIGINS, same_origin))
            ):
                raise HTTPException(403, "Provider keys can only be saved from the local harness.")
            media_type = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
            if request.method == "POST" and media_type != "application/json":
                raise HTTPException(400, "Send provider credentials as application/json.")
            try:
                return await handle(request)
            except RequestValidationError:
                # FastAPI's default errors can include the raw request input.
                raise HTTPException(400, "Invalid provider credential request.") from None

        return guarded
