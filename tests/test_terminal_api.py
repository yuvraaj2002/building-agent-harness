"""Tests for the workspace PTY terminal WebSocket endpoint."""

from __future__ import annotations

import asyncio
import sys
import types

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from harness.api.app import create_app
from harness.api.services import terminal as terminal_service
from harness.api.services.terminal import TerminalSession, WindowsTerminalSession


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("HARNESS_DATA_DIR", str(tmp_path / "data"))
    with TestClient(
        create_app(),
        base_url="http://127.0.0.1",
        client=("127.0.0.1", 12345),
    ) as test_client:
        yield test_client


def _create_session(client: TestClient, workspace_path) -> str:
    workspace_resp = client.post("/workspaces", json={"path": str(workspace_path)})
    assert workspace_resp.status_code == 200, workspace_resp.text
    workspace_id = workspace_resp.json()["id"]

    session_resp = client.post("/sessions", json={"workspace_id": workspace_id})
    assert session_resp.status_code == 201, session_resp.text
    return session_resp.json()["id"]


def test_terminal_nonexistent_session_closes(client: TestClient):
    with pytest.raises(WebSocketDisconnect) as exc_info:
        with client.websocket_connect("ws://127.0.0.1/sessions/nonexistent/terminal"):
            pass
    assert exc_info.value.code == 1008


def test_terminal_disallowed_origin_closes(client: TestClient, tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    session_id = _create_session(client, workspace)

    with pytest.raises(WebSocketDisconnect) as exc_info:
        with client.websocket_connect(
            f"ws://127.0.0.1/sessions/{session_id}/terminal",
            headers={"Origin": "https://evil.example"},
        ):
            pass
    assert exc_info.value.code == 1008


def test_terminal_echo_resize_and_clean_exit(client: TestClient, tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    session_id = _create_session(client, workspace)

    with client.websocket_connect(f"ws://127.0.0.1/sessions/{session_id}/terminal") as ws:
        ws.send_json({"type": "resize", "cols": 100, "rows": 30})
        ws.send_json({"type": "input", "data": "echo hello_terminal_test\n"})

        collected = []
        for _ in range(50):
            msg = ws.receive_json()
            if msg["type"] == "output":
                collected.append(msg["data"])
                if "hello_terminal_test" in "".join(collected):
                    break
        assert "hello_terminal_test" in "".join(collected)

        ws.send_json({"type": "input", "data": "exit 0\n"})
        saw_exit = False
        for _ in range(50):
            msg = ws.receive_json()
            if msg["type"] == "exit":
                assert msg["code"] == 0
                saw_exit = True
                break
        assert saw_exit


def _read_until(ws, needle: str, *, max_messages: int = 50) -> str:
    collected: list[str] = []
    for _ in range(max_messages):
        msg = ws.receive_json()
        if msg["type"] == "output":
            collected.append(msg["data"])
            joined = "".join(collected)
            if needle in joined:
                return joined
    return "".join(collected)


def test_terminal_multiple_concurrent_sessions_independent(client: TestClient, tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    session_id = _create_session(client, workspace)

    with client.websocket_connect(
        f"ws://127.0.0.1/sessions/{session_id}/terminal?terminal_id=term-1"
    ) as ws1:
        with client.websocket_connect(
            f"ws://127.0.0.1/sessions/{session_id}/terminal?terminal_id=term-2"
        ) as ws2:
            ws1.send_json({"type": "input", "data": "echo first_terminal_ok\n"})
            assert "first_terminal_ok" in _read_until(ws1, "first_terminal_ok")

            ws2.send_json({"type": "input", "data": "echo second_terminal_ok\n"})
            assert "second_terminal_ok" in _read_until(ws2, "second_terminal_ok")

            # Close ws1 and verify ws2 remains open and responsive.
            ws1.close()

            ws2.send_json({"type": "input", "data": "echo still_alive_ok\n"})
            assert "still_alive_ok" in _read_until(ws2, "still_alive_ok")

            ws2.send_json({"type": "input", "data": "exit 0\n"})
            saw_exit = False
            for _ in range(50):
                msg = ws2.receive_json()
                if msg["type"] == "exit":
                    assert msg["code"] == 0
                    saw_exit = True
                    break
            assert saw_exit


def test_terminal_windows_conpty_path(monkeypatch, tmp_path):
    created_ptys: list[object] = []

    class FakePTY:
        def __init__(self, cols: int, rows: int) -> None:
            self.init_size = (cols, rows)
            self.spawn_calls: list[tuple[str, str | None]] = []
            self.writes: list[str] = []
            self.sizes: list[tuple[int, int]] = []
            self.closed = False
            self._alive = True
            self._chunks = ["winpty_hello\r\n"]
            created_ptys.append(self)

        def spawn(self, shell: str, cwd: str | None = None) -> None:
            self.spawn_calls.append((shell, cwd))

        def write(self, data: str) -> None:
            self.writes.append(data)

        def set_size(self, cols: int, rows: int) -> None:
            self.sizes.append((cols, rows))

        def read(self) -> str:
            if self._chunks:
                return self._chunks.pop(0)
            self._alive = False
            return ""

        def isalive(self) -> bool:
            return self._alive

        def get_exitstatus(self) -> int:
            return 0

        def close(self) -> None:
            self.closed = True
            self._alive = False

    fake_winpty = types.ModuleType("winpty")
    fake_winpty.PTY = FakePTY  # type: ignore[attr-defined]

    monkeypatch.setattr(terminal_service.sys, "platform", "win32")
    monkeypatch.setitem(sys.modules, "winpty", fake_winpty)
    monkeypatch.setenv("COMSPEC", "C:\\Windows\\System32\\cmd.exe")

    async def exercise() -> None:
        session = TerminalSession.spawn(tmp_path, cols=100, rows=30)
        assert isinstance(session, WindowsTerminalSession)
        assert len(created_ptys) == 1
        fake_pty = created_ptys[0]
        assert isinstance(fake_pty, FakePTY)
        assert fake_pty.init_size == (100, 30)
        assert fake_pty.spawn_calls == [("C:\\Windows\\System32\\cmd.exe", str(tmp_path))]

        session.write("echo hi\r\n")
        assert fake_pty.writes == ["echo hi\r\n"]

        session.resize(600, 0)
        assert fake_pty.sizes == [(500, 1)]

        first = await session.read()
        eof = await session.read()
        assert first == "winpty_hello\r\n"
        assert eof is None

        exit_code = await session.wait_exit()
        assert exit_code == 0

        await session.close()
        assert fake_pty.closed is True

    asyncio.run(exercise())
