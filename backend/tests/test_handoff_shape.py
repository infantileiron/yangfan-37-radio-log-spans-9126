import json

import pytest

from src.business.algorithm import analyze
from src.business.demo import demo_rows
from src.business.handoff import project_handoff
from src.business.profile import PROFILE
from src.business.records import prepare
from src.utils.csv_data import digest, parse_csv, render_csv


def test_seed_round_trips_through_csv_schema():
    columns = PROFILE["columns"]
    keys = [column["key"] for column in columns]
    assert keys[:3] == ["sample_id", "program_id", "split"]
    rows = parse_csv(render_csv(demo_rows(), keys), columns)
    assert parse_csv(render_csv(rows, keys), columns) == rows
    assert digest(rows) == digest(parse_csv(render_csv(rows, keys), columns))


def test_handoff_reports_destinations_and_exclusions():
    result = analyze(demo_rows(), 20)
    handoff = project_handoff(result, set())
    assert set(handoff) == {"rows", "frequency_bands", "programs", "excluded"}
    json.dumps(handoff, ensure_ascii=False, allow_nan=False)
    assert handoff["programs"]
    assert all(item["split"] in {"训练", "校准", "留出"} for item in handoff["programs"])


def test_same_log_version_reruns_identically():
    rows = demo_rows()
    first = analyze([dict(row) for row in rows], 20)
    second = analyze([dict(row) for row in rows], 20)
    assert first["metrics"] == second["metrics"]
    assert first["provenance"] == second["provenance"]
    assert first["rows"] == second["rows"]


def test_pending_only_needs_no_program_id():
    rows = [dict(row) for row in demo_rows()]
    for row in rows:
        if row["split"] == "待处理":
            row["program_id"] = None
    result = analyze(rows, 20)
    estimated = {row["sample_id"] for row in result["rows"]}
    assert estimated == {row["sample_id"] for row in rows if row["split"] == "待处理"}
    assert result["provenance"]["excluded"] == []


def test_no_pending_is_an_error():
    rows = [dict(row) for row in demo_rows() if row["split"] != "待处理"]
    with pytest.raises(ValueError, match="待处理"):
        prepare(rows)
