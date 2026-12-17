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

The API uses one transcript per session as its durable store. Direct sessions
use the selected directory for workspace identity, with or without Git.
Isolated sessions use the source repository. Sessions without a workspace use
`<data-root>/unbound/sessions/<session-id>/transcript.jsonl`.

On reopen, the session store replays the transcript to restore metadata,
messages, context, and usage. Replay reads recorded tool outcomes without
executing tools. If an earlier tool call has no recorded result, the next model
request identifies its outcome as unknown.

Clearing a session atomically replaces the transcript with a fresh start record
that retains the session and workspace metadata. Deletion removes the transcript
and retains the worktree. Creation errors clean up the new transcript and
worktree.

## Importing legacy sessions

The previous API stored session snapshots in `.harness/sessions.db`. With the
harness stopped, preview the one-time import and then apply it.

```sh
uv run python scripts/migrate_sessions_to_jsonl.py .harness/sessions.db
uv run python scripts/migrate_sessions_to_jsonl.py .harness/sessions.db --apply
```

Use `--data-dir` if the destination differs from the default or
`HARNESS_DATA_DIR`. The importer opens SQLite read-only and preserves existing
transcript events. The API uses JSONL after import.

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
These updates preserve timeout adjustments and final run usage. The API replays these records to restore conversation history.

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
