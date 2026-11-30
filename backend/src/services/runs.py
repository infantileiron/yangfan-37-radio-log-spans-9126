import logging

from fastapi import HTTPException
from redis.exceptions import RedisError
from sqlalchemy import func, select

from src.business.profile import PROFILE
from src.config.settings import Session, redis
from src.constants.workflow import Stage
from src.models.dataset import Dataset
from src.models.review import Review
from src.models.run import Run
from src.schemas.resources import run_view
from src.services import datasets
from src.services.audit import record

WAKE_KEY = "workbench:wake"
logger = logging.getLogger(__name__)


def require(db, run_id):
    run = db.get(Run, run_id)
    if run is None:
        raise HTTPException(404, "计算单不存在。")
    return run


def list_runs():
    with Session() as db:
        return [run_view(run) for run in db.scalars(select(Run).order_by(Run.created_at.desc(), Run.id.desc()))]


def submit(body, actor):
    control = PROFILE["parameter"]
    if not control["min"] <= body.parameter <= control["max"]:
        raise HTTPException(422, f"「{control['label']}」超出允许范围。")
    with Session.begin() as db:
        # Lock the log version so concurrent submissions receive distinct
        # revisions instead of both claiming the same next number.
        db.scalar(select(Dataset.id).where(Dataset.id == body.dataset_id).with_for_update())
        datasets.require(db, body.dataset_id)
        latest = db.scalar(select(func.max(Run.revision)).where(Run.dataset_id == body.dataset_id))
        run = Run(dataset_id=body.dataset_id, label=body.label, parameter=body.parameter,
                  actor=actor, revision=(latest or 0) + 1)
        db.add(run)
        db.flush()
        record(db, actor, "run_queued", run.id)
        response = run_view(run)
    try:
        with redis.pipeline() as commands:
            commands.lpush(WAKE_KEY, run.id)
            commands.ltrim(WAKE_KEY, 0, 99)
            commands.execute()
    except RedisError:
        logger.warning("Redis wake signal failed for %s. Worker will poll the database.", run.id)
    return response


def active(db, dataset_id):
    """Resolve the handoff currently in force for one log version.

    The highest succeeded revision is authoritative, so a recompute replaces the
    old handoff only once it has fully succeeded. A newer revision that was
    interrupted (running) or failed stays visible as pending work so callers can
    flag the current handoff as awaiting update, while the old handoff is served.
    """
    succeeded = db.scalars(
        select(Run).where(Run.dataset_id == dataset_id, Run.status == Stage.SUCCEEDED.value)
        .order_by(Run.revision.desc(), Run.created_at.desc()).limit(1)
    ).first()
    if succeeded is None:
        return None, None, None
    newer = db.scalars(
        select(Run).where(Run.dataset_id == dataset_id, Run.revision > succeeded.revision,
                          Run.status != Stage.SUCCEEDED.value)
        .order_by(Run.revision.desc()).limit(1)
    ).first()
    review = db.scalar(select(Review).where(Review.run_id == succeeded.id))
    return succeeded, review, newer


def state(db, run):
    """Describe where one run sits relative to its log version's handoff."""
    current, _, newer = active(db, run.dataset_id)
    return {
        "revision": run.revision,
        "superseded": current is not None and current.revision > run.revision,
        "awaiting_update": current is not None and newer is not None,
        "handoff_run_id": current.id if current else None,
    }
