import os

os.environ.setdefault("DATABASE_URL", "sqlite://")
os.environ.setdefault("REDIS_URL", "redis://127.0.0.1:6379/0")
os.environ.setdefault("JWT_SECRET", "test-secret-of-at-least-32-characters")
os.environ.setdefault("JWT_ISSUER", "test")

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from src.business import routes
from src.constants.workflow import Decision, Stage
from src.models.dataset import Dataset
from src.models.review import Review
from src.models.run import Run
from src.services import exports, runs
from src.services.datasets import save_in

RESULT = {
    "rows": [
        {"sample_id": "HB-P01", "program_id": "HB-P01", "band": "31 米",
         "estimated": 10.0, "floor": 6.9, "missing": 13.1, "decision": "补听"},
    ],
    "metrics": [],
    "notes": [],
    "provenance": {
        "destinations": [{"program_id": "HB-T01", "split": "训练", "sample_ids": ["HB-T01"]}],
        "excluded": [{"sample_id": "HB-X01", "split": "训练"}],
    },
}


@pytest.fixture()
def db(monkeypatch):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    factory = sessionmaker(engine, expire_on_commit=False)
    for module in (routes, exports, runs):
        monkeypatch.setattr(module, "Session", factory)
    Dataset.metadata.create_all(engine, tables=[Dataset.__table__, Run.__table__, Review.__table__])
    with factory.begin() as session:
        dataset, _ = save_in(session, "log", [{"sample_id": "HB-P01"}], "seed", audit=False)
        session.add(Run(id="run-1", dataset_id=dataset.id, label="a", parameter=20, actor="a",
                        revision=1, status=Stage.SUCCEEDED.value, result=RESULT))
        session.add(Review(run_id="run-1", decision=Decision.APPROVE.value, samples=["HB-P01"],
                           note="ok", reviewer="r", version=1))
        session.add(Run(id="run-2", dataset_id=dataset.id, label="b", parameter=20, actor="a",
                        revision=2, status=Stage.RUNNING.value))
    return factory


def test_serves_old_handoff_and_marks_awaiting_update(db):
    with db() as session:
        dataset_id = session.query(Dataset).one().id
    payload = routes.get_handoff("run-2") if False else None  # run-2 not succeeded directly
    # Ask via the succeeded run while a newer revision is in flight.
    payload = routes.get_handoff("run-1")
    assert payload["run_id"] == "run-1"
    assert payload["revision"] == 1
    assert payload["awaiting_update"] is True
    assert payload["pending_revision"] == 2
    assert payload["frequency_bands"]["31 米"]["approved_replay"] == ["HB-P01"]
    assert payload["programs"][0]["program_id"] == "HB-T01"
    assert payload["excluded"][0]["sample_id"] == "HB-X01"


def test_requesting_running_revision_still_returns_current_handoff(db):
    payload = routes.get_handoff("run-2")
    assert payload["run_id"] == "run-1"
    assert payload["requested_run_id"] == "run-2"
    assert payload["superseded"] is True


def test_no_handoff_until_first_success(db):
    with db.begin() as session:
        fresh, _ = save_in(session, "new log", [{"sample_id": "HB-Z01"}], "seed", audit=False)
        session.add(Run(id="run-9", dataset_id=fresh.id, label="q",
                        parameter=20, actor="a", revision=1, status=Stage.QUEUED.value))
    with pytest.raises(HTTPException) as exc:
        routes.get_handoff("run-9")
    assert exc.value.status_code == 409
