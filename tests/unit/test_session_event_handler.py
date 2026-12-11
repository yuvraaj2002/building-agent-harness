from concurrent.futures import ThreadPoolExecutor

import pytest

from harness.events import RuntimeEvent
from harness.session_events import TranscriptStore
from harness.session_events.event_handler import SessionEventHandler, TranscriptRecordingError


def test_handler_records_before_forwarding_and_omits_deltas(tmp_path):
    transcript = TranscriptStore(tmp_path).open_session(workspace_root=None, session_id="s")
    delivered = []

    def forward(event):
        if "delta" not in event.data:
            assert transcript.read_events()[-1].type == event.type
        delivered.append(event)

    handler = SessionEventHandler(transcript, session_id="s", run_id="r", forward=forward)
    handler.emit(RuntimeEvent(type="assistant", data={"delta": "hello"}))
    handler.emit(RuntimeEvent(type="thinking", data={"delta": "working"}))
    handler.emit(RuntimeEvent(type="tool_call", data={"id": "t", "name": "read_file", "arguments": {}}))
    records = transcript.read_events()
    assert len(records) == 1
    assert records[0].session_id == "s"
    assert records[0].run_id == records[0].turn_id == "r"
    assert records[0].tool_call_id == "t"
    assert len(delivered) == 3


def test_handler_serializes_recording_and_delivery(tmp_path):
    transcript = TranscriptStore(tmp_path).open_session(workspace_root=None, session_id="s")
    delivered = []
    handler = SessionEventHandler(transcript, session_id="s", forward=delivered.append)
    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(lambda i: handler.emit(RuntimeEvent(type="tool_call", data={"id": str(i)})), range(30)))
    assert [record.payload for record in transcript.read_events()] == [event.data for event in delivered]


def test_recording_failure_blocks_normal_delivery_and_supports_emergency_error(tmp_path, monkeypatch):
    transcript = TranscriptStore(tmp_path).open_session(workspace_root=None, session_id="s")
    delivered = []
    handler = SessionEventHandler(transcript, session_id="s", forward=delivered.append)

    def fail(event):
        raise OSError("disk full")

    monkeypatch.setattr(transcript, "append", fail)
    with pytest.raises(TranscriptRecordingError, match="disk full"):
        handler.emit(RuntimeEvent(type="tool_call", data={"id": "t"}))
    assert delivered == []
    with pytest.raises(TranscriptRecordingError):
        handler.emit(RuntimeEvent(type="assistant", data={"delta": "late"}))
    handler.finish_error(RuntimeError("failed"), {"status": "error"})
    assert [e.type for e in delivered] == ["error", "done"]
    assert delivered[0].data["code"] == "transcript_recording_failed"
    assert "disk full" in delivered[0].data["message"]
