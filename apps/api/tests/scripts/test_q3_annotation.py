from __future__ import annotations

import json
from pathlib import Path

from scripts import eval_corpus
from scripts.q3_annotation import (
    Q3_SCORE_COLUMNS,
    adjudicate_q3_annotation_rows,
    q3_annotation_document,
    q3_annotation_sheet_rows,
)
from tests.eval.eval_schema_helpers import load_schema, validate


def _filled(row: dict[str, object], *, decision: str = "PASS") -> dict[str, object]:
    out = dict(row)
    values = {
        "room_type_match": "1",
        "visible_opening_recall": "1",
        "unexpected_opening_count": "0",
        "opening_position_match": "1",
        "core_furniture_recall": "1",
        "furniture_position_match": "1",
        "camera_composition_match": "1",
        "wireframe_or_placeholder_detected": "0",
        "severe_structure_drift": "0",
        "aesthetic_score": "0.8",
        "decision": decision,
    }
    for field, value in values.items():
        out[f"{field}_a"] = value
        out[f"{field}_b"] = value
    return out


def test_q3_sheet_has_case_output_split_and_strata() -> None:
    manifest = eval_corpus.manifest_document(eval_corpus.build_corpus())
    rows = q3_annotation_sheet_rows(manifest, attempt_alias="q3-run")
    assert len(rows) == sum(case["outputs_per_case"] for case in manifest["cases"])
    assert "room_type_match_a" in Q3_SCORE_COLUMNS
    assert "decision_final" in Q3_SCORE_COLUMNS
    assert {row["split"] for row in rows} == {"calibration", "holdout"}
    assert all(row["attempt_alias"] == "q3-run" for row in rows)


def test_q3_adjudication_requires_complete_consensus_and_validates_schema() -> None:
    manifest = eval_corpus.manifest_document(eval_corpus.build_corpus())
    row = _filled(q3_annotation_sheet_rows(manifest, attempt_alias="q3-run")[0])
    records, disagreements = adjudicate_q3_annotation_rows(
        [row], rater_alias_a="rater-a", rater_alias_b="rater-b"
    )
    assert disagreements == []
    assert records[0]["adjudication"]["status"] == "agree"
    assert records[0]["adjudication"]["final"]["decision"] == "PASS"
    document = q3_annotation_document(records, eval_set=manifest["eval_set"])
    validate(document, load_schema("q3-human-annotation-v1"))


def test_q3_disagreement_uses_complete_final_row() -> None:
    manifest = eval_corpus.manifest_document(eval_corpus.build_corpus())
    row = _filled(q3_annotation_sheet_rows(manifest, attempt_alias="q3-run")[0])
    row["room_type_match_b"] = "0"
    for column in Q3_SCORE_COLUMNS:
        if column.endswith("_a"):
            field = column[:-2]
            row[f"{field}_final"] = row[column]
    records, disagreements = adjudicate_q3_annotation_rows(
        [row],
        rater_alias_a="rater-a",
        rater_alias_b="rater-b",
        adjudicator_alias="lead-01",
    )
    assert disagreements == [row]
    assert records[0]["adjudication"]["status"] == "adjudicated"
    assert records[0]["adjudication"]["adjudicator_alias"] == "lead-01"


def test_q3_missing_rating_becomes_unknown_not_pass() -> None:
    manifest = eval_corpus.manifest_document(eval_corpus.build_corpus())
    row = _filled(q3_annotation_sheet_rows(manifest, attempt_alias="q3-run")[0])
    row["core_furniture_recall_a"] = ""
    records, disagreements = adjudicate_q3_annotation_rows(
        [row], rater_alias_a="rater-a", rater_alias_b="rater-b"
    )
    assert disagreements == [row]
    assert records[0]["raters"][0]["label"]["decision"] == "UNKNOWN"
    assert records[0]["adjudication"]["final"]["decision"] == "UNKNOWN"


def test_q3_example_is_schema_valid() -> None:
    path = (
        Path(__file__).parents[2]
        / "eval"
        / "annotations"
        / "q3-human-annotation-v1.example.json"
    )
    validate(json.loads(path.read_text(encoding="utf-8")), load_schema("q3-human-annotation-v1"))


def test_q3_evaluation_config_example_is_schema_valid() -> None:
    path = (
        Path(__file__).parents[2]
        / "eval"
        / "annotations"
        / "q3-evaluation-config-v1.example.json"
    )
    validate(json.loads(path.read_text(encoding="utf-8")), load_schema("q3-evaluation-config-v1"))


def test_q3_pilot_manifest_has_exactly_thirty_outputs_and_is_family_isolated() -> None:
    path = Path(__file__).parents[2] / "eval" / "manifests" / "q3-pilot-30-v1.json"
    manifest = json.loads(path.read_text(encoding="utf-8"))
    validate(manifest, load_schema("eval-manifest-v1"))
    assert len(manifest["cases"]) == 10
    assert sum(case["outputs_per_case"] for case in manifest["cases"]) == 30
    assert sum(case["split"] == "calibration" for case in manifest["cases"]) == 7
    assert sum(case["split"] == "holdout" for case in manifest["cases"]) == 3
    family_splits: dict[str, set[str]] = {}
    for case in manifest["cases"]:
        family = eval_corpus.family_of_case(case["case_id"])
        family_splits.setdefault(family, set()).add(case["split"])
    assert all(len(splits) == 1 for splits in family_splits.values())
