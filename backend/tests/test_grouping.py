from collections import Counter

import pytest

from src.business.algorithm import analyze
from src.business.demo import demo_rows
from src.business.records import prepare


def by_program(result):
    return {item["program_id"]: item for item in result["provenance"]["destinations"]}


def clone(base):
    return [dict(row) for row in base]


def test_same_program_never_straddles_splits():
    rows = clone(demo_rows())
    # Give a training record the original program id of a held-out program.
    rows[0]["program_id"] = "HB-H01"
    destinations = by_program(analyze(rows, 20))
    assert destinations["HB-H01"]["split"] == "留出"


def test_held_out_program_stays_held_out_after_backfill():
    rows = clone(demo_rows())
    first = by_program(analyze(rows, 20))
    program = "HB-T01"
    assert first[program]["split"] == "训练"
    # Backfill the same program id onto a record currently marked 留出; the
    # program's earlier 留出 peers must still keep it in 留出 after recompute.
    peer = next(row for row in rows if row["split"] == "留出")
    peer["program_id"] = program
    second = by_program(analyze(rows, 20))
    assert second[program]["split"] == "留出"
    assert set(second[program]["sample_ids"]) == set(first[program]["sample_ids"]) | {peer["sample_id"]}


def test_missing_program_ids_are_excluded_everywhere():
    rows = clone(demo_rows())
    rows[0]["program_id"] = None
    rows[200]["program_id"] = ""
    result = analyze(rows, 20)
    excluded = {item["sample_id"] for item in result["provenance"]["excluded"]}
    assert excluded == {rows[0]["sample_id"], rows[200]["sample_id"]}
    assert {row["sample_id"] for row in result["rows"]} == {
        row["sample_id"] for row in rows if row["split"] == "待处理"
    }
    for destination in result["provenance"]["destinations"]:
        assert not (excluded & set(destination["sample_ids"]))


def test_rerun_is_stable_and_order_independent():
    base = demo_rows()
    reference = analyze(clone(base), 20)
    shuffled = clone(base)
    shuffled.reverse()
    again = analyze(shuffled, 20)
    assert [(r["sample_id"], r["estimated"], r["missing"], r["decision"]) for r in reference["rows"]] == [
        (r["sample_id"], r["estimated"], r["missing"], r["decision"]) for r in again["rows"]
    ]
    assert reference["provenance"]["destinations"] == again["provenance"]["destinations"]
    assert reference["metrics"] == again["metrics"]


def test_programs_are_covered_exactly_once():
    result = analyze(demo_rows(), 20)
    seen = Counter()
    for destination in result["provenance"]["destinations"]:
        for sample in destination["sample_ids"]:
            seen[sample] += 1
    assert set(seen.values()) == {1}
    history = [row["sample_id"] for row in demo_rows() if row["split"] != "待处理"]
    assert set(seen) == set(history)


def test_threshold_counts_eligible_programs_not_records():
    rows = clone(demo_rows())
    for row in rows:
        if row["split"] == "训练":
            row["program_id"] = "SAME"
    with pytest.raises(ValueError, match="训练"):
        prepare(rows)
