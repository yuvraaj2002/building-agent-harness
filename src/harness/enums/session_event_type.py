from enum import StrEnum


class SessionEventType(StrEnum):
    """Event names shared by the runtime, transcripts, and SSE."""

    SESSION_STARTED = "session_started"
    SESSION_IMPORTED = "session_imported"
    SESSION_UPDATED = "session_updated"
    USER_MESSAGE = "user_message"
    ASSISTANT_MESSAGE = "assistant_message"
    MESSAGE_UPDATED = "message_updated"
    RUN_STARTED = "run_started"
    BUDGET_EXHAUSTED = "budget_exhausted"
    RUN_TIMEOUT = "run_timeout"
    THINKING = "thinking"
    TOOL_CALL = "tool_call"
    TOOL_APPROVAL_REQUESTED = "tool_approval_requested"
    TOOL_APPROVAL_RESOLVED = "tool_approval_resolved"
    TOOL_RESULT = "tool_result"
    ASSISTANT = "assistant"
    DONE = "done"
    ERROR = "error"
    CONTEXT_UPDATED = "context_updated"
    COMPACTION_REQUIRED = "compaction_required"
    COMPACTION_STARTED = "compaction_started"
    COMPACTION_COMPLETED = "compaction_completed"
    COMPACTION_FAILED = "compaction_failed"
