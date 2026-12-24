"""Local-only decisions on live tool approval requests."""

from fastapi import APIRouter, Depends, HTTPException, Response, status
from pydantic import BaseModel

from harness.tools.approvals import ApprovalDecision
from harness.api.deps import get_session_store
from harness.api.local import require_local_settings_write
from harness.api.store import SessionRepository

router = APIRouter(tags=["approvals"])


class ApprovalDecisionRequest(BaseModel):
    decision: ApprovalDecision


@router.post(
    "/sessions/{session_id}/runs/{run_id}/approvals/{approval_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(require_local_settings_write)],
)
def decide_tool_approval(
    session_id: str,
    run_id: str,
    approval_id: str,
    body: ApprovalDecisionRequest,
    store: SessionRepository = Depends(get_session_store),
) -> Response:
    """Resolve a pending approval for exactly the specified run and prompt."""
    if not store.approvals.submit_decision(session_id, run_id, approval_id, body.decision):
        raise HTTPException(status.HTTP_409_CONFLICT, detail={"error": "approval_not_pending"})
    return Response(status_code=status.HTTP_204_NO_CONTENT)
