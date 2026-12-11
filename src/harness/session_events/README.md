# Transcript storage

`TranscriptStore` stores append-only JSONL outside the workspace. On macOS the
base directory is `~/Library/Application Support/Harness`; `HARNESS_DATA_DIR`
or the constructor's `data_root` overrides it. Linux uses the XDG data directory.
The writer currently supports macOS/Linux file locking.

```python
from harness.session_events import TranscriptStore
from harness.session_events.events import SessionEvent, SessionEventType

transcript = TranscriptStore().open_session(
    workspace_root="/absolute/path/to/project",
    session_id="session-123",
)
transcript.append(SessionEvent(
    type=SessionEventType.USER_MESSAGE,
    turn_id="turn-1",
    payload={"content": "Inspect this project"},
))
```

Workspace IDs are full SHA-256 hashes of canonical absolute paths. Symlink aliases
share an ID; moved folders and separate clones do not. Pass the original source
repository for sessions running in generated worktrees if they should share a
workspace identity. No Git command or repository modification is needed.

Opening a session creates an empty transcript or preserves the existing file.
Callers supply session metadata through a `session_started` event. Events carry
IDs, UTC timestamps, schema versions and optional turn/tool correlation IDs.
Use the same tool_call_id for each request and its result. Appends lock the file,
flush and fsync before returning. Partial trailing records require explicit
recovery; the module never truncates them. Read operations validate stored events.

The API initializes one store at startup. `POST /sessions` creates a transcript
and durably appends `session_started` before saving the new session in SQLite.
Repository sessions use `source_repo` for their workspace identity; sessions
without a repository use `<data-root>/unbound/sessions/<session-id>/transcript.jsonl`.
Creation errors clean up the new transcript and worktree. Session deletion also
removes the transcript, while retaining worktree files as before.

The explicit `Transcript.clear()` operation truncates a transcript under its
exclusive file lock and fsyncs the empty file. The `/sessions/{id}/clear`
endpoint uses it together with clearing SQLite messages and context state. This
is an intentional exception to ordinary append-only transcript handling.

SQLite and the filesystem do not share an atomic transaction: abrupt process
termination during creation/deletion may leave an orphaned file. Automatic crash
reconciliation is not implemented. Changing the data root or moving the source
repository also requires explicit migration of existing transcripts.

## Runtime event flow

`events.py` defines the event models, the shared `SessionEventType` enum,
and the handler that records and forwards events. Enum values are the names
used in JSONL and SSE. `transcript.py` handles storage and file locking.

`SessionEventHandler` is the shared recording/forwarding layer. Producers emit
`RuntimeEvent` values; the handler snapshots them into the `SessionEvent`
envelope, adds session/run IDs and a UTC timestamp, appends durably, then maps
the event to the existing SSE format. `TranscriptEvent` is a compatibility alias
for `SessionEvent`, not a separate schema.

User and complete assistant messages, tool calls/results, run lifecycle states,
errors, step budgets and timeouts are durable. Assistant tool-request messages
are recorded even when there is no visible assistant text. Records with
`message_index` contain complete message snapshots; `message_updated` records
replace that index in a reconstructed view without rewriting earlier JSONL.
These updates preserve timeout adjustments and final run usage. The API still
loads conversation history from SQLite; transcript replay is not integrated.

Content/thinking token deltas pass through the same handler to the UI but are
not written or fsynced individually. Complete assistant content is durable once
generation returns. Interrupted partial streams and thinking deltas are not
recoverable from JSONL.

The handler serializes appends and delivery. A recording failure latches the
handler, aborts further normal processing and blocks tool dispatch. An emergency
SSE error (`transcript_recording_failed`) and error completion bypass recording.
A failure before streaming starts returns an HTTP 500 with that error code.
Already executing operations cannot be rolled back; timeout results retain an
explicit unknown-outcome status.

The worker records errors/completion and releases resources independently of the
SSE consumer. Disconnecting the client does not stop transcript recording. A
session stays busy while timed-out operations are still finishing.

SQLite and JSONL remain separate writes, with no crash-atomic dual-store
transaction. Existing conversations are not backfilled: an old session's new
transcript starts with the next recorded turn. Summarization, automatic recovery
and model-context reconstruction remain outside this implementation.
