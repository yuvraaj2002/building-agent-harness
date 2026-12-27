"""WebSocket route bridging a workspace PTY terminal to the UI."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

from fastapi import APIRouter, Query, WebSocket, WebSocketDisconnect

from harness.api.local import LOCAL_UI_ORIGINS, is_loopback
from harness.api.services.terminal import TerminalManager, TerminalSession
from harness.api.store import SessionRepository

router = APIRouter(prefix="/sessions", tags=["terminal"])


def _is_local_websocket(websocket: WebSocket) -> bool:
    origin = websocket.headers.get("origin")
    scheme = "https" if websocket.url.scheme == "wss" else "http"
    same_origin = f"{scheme}://{websocket.url.netloc}"
    return (
        is_loopback(websocket.url.hostname)
        and websocket.client is not None
        and is_loopback(websocket.client.host)
        and (origin is None or origin in (*LOCAL_UI_ORIGINS, same_origin))
    )


async def _forward_pty_output(websocket: WebSocket, pty_session: TerminalSession) -> None:
    while True:
        text = await pty_session.read()
        if text is None:
            break
        await websocket.send_json({"type": "output", "data": text})
    exit_code = await pty_session.wait_exit()
    await websocket.send_json({"type": "exit", "code": exit_code})
    await websocket.close(code=1000)


async def _forward_ws_input(websocket: WebSocket, pty_session: TerminalSession) -> None:
    while True:
        raw = await websocket.receive_text()
        try:
            msg = json.loads(raw)
        except json.JSONDecodeError:
            continue
        if not isinstance(msg, dict):
            continue
        msg_type = msg.get("type")
        if msg_type == "input":
            data = msg.get("data")
            if isinstance(data, str):
                pty_session.write(data)
        elif msg_type == "resize":
            cols = msg.get("cols")
            rows = msg.get("rows")
            if isinstance(cols, int) and isinstance(rows, int):
                pty_session.resize(cols, rows)


@router.websocket("/{session_id}/terminal")
async def terminal_websocket(
    websocket: WebSocket,
    session_id: str,
    terminal_id: str | None = Query(default=None),
) -> None:
    """Attach a WebSocket client to a PTY shell in the session's workspace."""
    _ = terminal_id
    if not _is_local_websocket(websocket):
        await websocket.close(code=1008)
        return

    sessions: SessionRepository = websocket.app.state.sessions
    session = sessions.get(session_id)
    if session is None or not session.workspace or not Path(session.workspace).is_dir():
        await websocket.close(code=1008)
        return

    await websocket.accept()
    manager: TerminalManager = websocket.app.state.terminal_manager
    pty_session = manager.spawn(session.workspace)

    output_task = asyncio.create_task(_forward_pty_output(websocket, pty_session))
    input_task = asyncio.create_task(_forward_ws_input(websocket, pty_session))
    try:
        done, pending = await asyncio.wait(
            {output_task, input_task},
            return_when=asyncio.FIRST_COMPLETED,
        )
        for task in pending:
            task.cancel()
        await asyncio.gather(*pending, return_exceptions=True)
        for task in done:
            exc = task.exception()
            if exc is not None and not isinstance(exc, WebSocketDisconnect):
                raise exc
    except WebSocketDisconnect:
        pass
    finally:
        await manager.close_session(pty_session)
