from fastapi import APIRouter, HTTPException

from src.config.settings import Session
from src.constants.workflow import Decision, Stage
from src.services import runs
from src.services.reviews import lookup
from .handoff import project_handoff

router = APIRouter()


@router.get("/domain/broadcast-recapture/{run_id}", summary="频段补听单")
def get_handoff(run_id: str):
    with Session() as db:
        run = runs.require(db, run_id)
        current, review, newer = runs.active(db, run.dataset_id)
        if current is None:
            if run.status != Stage.SUCCEEDED.value or run.result is None:
                raise HTTPException(409, "实算完成后才能查询业务交接单。")
            current, review, newer = run, lookup(db, run_id), None
        approved = set(review.samples) if review and review.decision == Decision.APPROVE.value else set()
        # Serve the handoff in force. A newer revision only replaces it once it
        # has fully succeeded; until then the old one is flagged for update.
        return {
            "run_id": current.id,
            "requested_run_id": run_id,
            "revision": current.revision,
            "superseded": current.id != run_id,
            "awaiting_update": newer is not None,
            "pending_revision": newer.revision if newer else None,
            **project_handoff(current.result, approved),
        }
