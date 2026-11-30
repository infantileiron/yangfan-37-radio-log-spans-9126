import os

os.environ.setdefault("DATABASE_URL", "sqlite://")
os.environ.setdefault("REDIS_URL", "redis://127.0.0.1:6379/0")
os.environ.setdefault("JWT_SECRET", "test-secret-of-at-least-32-characters")
os.environ.setdefault("JWT_ISSUER", "test")

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from src.constants.workflow import Decision, Stage
from src.models.review import Review
from src.models.run import Run
from src.services import runs


def factory():
    engine = create_engine("sqlite://")
    Run.metadata.create_all(engine, tables=[Run.__table__, Review.__table__])
    return sessionmaker(engine, expire_on_commit=False)


def make(db, revision, status, dataset_id="d", run_id=None):
    run = Run(id=run_id or f"run-{revision}", dataset_id=dataset_id, label="x", parameter=20,
              actor="a", revision=revision, status=status, result={"rows": [], "provenance": {}})
    db.add(run)
    return run


def approve(db, run, decision=Decision.APPROVE):
    db.add(Review(run_id=run.id, decision=decision.value, samples=[], note="ok",
                  reviewer="r", version=run.revision))


def test_interrupted_recompute_keeps_previous_handoff():
    db = factory()()
    old = make(db, 1, Stage.SUCCEEDED.value)
    approve(db, old)
    make(db, 2, Stage.RUNNING.value)
    db.flush()
    current, review, newer = runs.active(db, "d")
    assert current.id == "run-1" and review.run_id == "run-1"
    assert newer.id == "run-2"
    assert runs.state(db, old)["awaiting_update"] is True


def test_failed_recompute_does_not_replace_handoff():
    db = factory()()
    old = make(db, 1, Stage.SUCCEEDED.value)
    approve(db, old)
    make(db, 2, Stage.FAILED.value)
    db.flush()
    current, _, newer = runs.active(db, "d")
    assert current.id == "run-1"
    # A failed newer revision never replaces the old handoff, but it does leave
    # the handoff marked as awaiting a successful update.
    assert newer.id == "run-2"
    assert runs.state(db, old)["awaiting_update"] is True


def test_completed_recompute_swaps_handoff():
    db = factory()()
    old = make(db, 1, Stage.SUCCEEDED.value)
    approve(db, old)
    new = make(db, 2, Stage.SUCCEEDED.value)
    approve(db, new, Decision.HOLD)
    db.flush()
    current, review, newer = runs.active(db, "d")
    assert current.id == "run-2" and review.run_id == "run-2"
    assert newer is None
    assert runs.state(db, old)["superseded"] is True
    assert runs.state(db, new)["superseded"] is False


def test_handoff_is_scoped_to_dataset_version():
    db = factory()()
    make(db, 1, Stage.SUCCEEDED.value, dataset_id="a", run_id="run-a")
    make(db, 1, Stage.SUCCEEDED.value, dataset_id="b", run_id="run-b")
    db.flush()
    assert runs.active(db, "a")[0].dataset_id == "a"
    assert runs.active(db, "b")[0].dataset_id == "b"
