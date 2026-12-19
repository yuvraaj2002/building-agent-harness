"""HTTP endpoints for pending instructions on active runs."""

from fastapi import APIRouter, Depends, HTTPException, Response, status

from harness.api.deps import get_session_store
from harness.api.schemas.steering import SteerRunRequest, UpdateSteerRequest
from harness.api.store import SessionRepository

router = APIRouter(prefix="/steering", tags=["steering"])


@router.post("/sessions/{session_id}/runs/{run_id}", status_code=status.HTTP_202_ACCEPTED)
def steer_run(
    session_id: str,
    run_id: str,
    body: SteerRunRequest,
    store: SessionRepository = Depends(get_session_store),
) -> dict[str, str]:
    """Store one pending instruction for the specified active run."""
    if (body.session_id, body.run_id) != (session_id, run_id):
        raise HTTPException(422, detail={"error": "steer_target_mismatch"})
    content = body.content.strip()
    if not content:
        raise HTTPException(422, "content must not be blank")
    steer = store.queue_steer(session_id, run_id, content)
    if isinstance(steer, str):
        raise HTTPException(409, detail={"error": steer})
    return {"status": "pending", "run_id": run_id, "steer_id": steer.steer_id}


@router.put("/sessions/{session_id}/runs/{run_id}/{steer_id}")
def update_steer(
    session_id: str,
    run_id: str,
    steer_id: str,
    body: UpdateSteerRequest,
    store: SessionRepository = Depends(get_session_store),
) -> dict[str, str]:
    """Replace the instruction only if this steer is still pending."""
    content = body.content.strip()
    if not content:
        raise HTTPException(422, "content must not be blank")
    conflict = store.update_pending_steer(session_id, run_id, steer_id, content)
    if conflict is not None:
        raise HTTPException(409, detail={"error": conflict})
    return {"status": "pending", "run_id": run_id, "steer_id": steer_id}


@router.delete("/sessions/{session_id}/runs/{run_id}/{steer_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_steer(
    session_id: str,
    run_id: str,
    steer_id: str,
    store: SessionRepository = Depends(get_session_store),
) -> Response:
    """Remove a steer while it is still pending for this run."""
    conflict = store.delete_pending_steer(session_id, run_id, steer_id)
    if conflict is not None:
        raise HTTPException(409, detail={"error": conflict})
    return Response(status_code=status.HTTP_204_NO_CONTENT)
