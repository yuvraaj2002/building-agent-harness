"""Coordinate tool approval requests, decisions, cancellation, and expiry."""

from collections.abc import Callable
from dataclasses import dataclass, field
from threading import Event, Lock
from time import monotonic
from typing import Literal
from uuid import uuid4

ApprovalDecision = Literal["approve", "deny"]
ApprovalOutcome = Literal["approved", "denied", "expired", "cancelled"]
_DISCONNECT_POLL_SECONDS = 0.05


@dataclass
class _PendingApproval:
    approval_id: str
    expires_at: float
    disconnected: Event
    decided: Event = field(default_factory=Event)
    outcome: Literal["approved", "denied"] | None = None


class ApprovalBroker:
    """Keep at most one live prompt per session/run, independent of transcripts."""

    def __init__(self) -> None:
        self._lock = Lock()
        self._pending: dict[tuple[str, str], _PendingApproval] = {}

    def wait_for_decision(
        self,
        session_id: str,
        run_id: str,
        expires_at: float,
        disconnected: Event,
        announce: Callable[[str], None],
    ) -> tuple[str | None, ApprovalOutcome]:
        """Register and announce a prompt; return no ID if it never registered."""
        key = (session_id, run_id)
        with self._lock:
            if disconnected.is_set() or key in self._pending:
                return None, "cancelled"
            if monotonic() >= expires_at:
                return None, "expired"
            pending = _PendingApproval(str(uuid4()), expires_at, disconnected)
            self._pending[key] = pending

        try:
            announce(pending.approval_id)
            while True:
                with self._lock:
                    if disconnected.is_set():
                        return pending.approval_id, "cancelled"
                    if pending.outcome is not None:
                        return pending.approval_id, pending.outcome
                    remaining = expires_at - monotonic()
                    if remaining <= 0:
                        return pending.approval_id, "expired"
                # Submissions wake the waiter immediately; disconnects have a separate event.
                pending.decided.wait(min(_DISCONNECT_POLL_SECONDS, remaining))
        finally:
            with self._lock:
                del self._pending[key]

    def submit_decision(
        self,
        session_id: str,
        run_id: str,
        approval_id: str,
        decision: ApprovalDecision,
    ) -> bool:
        """Accept a decision only for this exact, still-live prompt."""
        with self._lock:
            pending = self._pending.get((session_id, run_id))
            if (
                pending is None
                or pending.approval_id != approval_id
                or pending.outcome is not None
                or pending.disconnected.is_set()
                or monotonic() >= pending.expires_at
            ):
                return False
            if decision == "approve":
                pending.outcome = "approved"
            elif decision == "deny":
                pending.outcome = "denied"
            else:
                return False
            pending.decided.set()
            return True
