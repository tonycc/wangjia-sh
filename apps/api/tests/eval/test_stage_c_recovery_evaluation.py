"""阶段 C execute 固定集与双盲标签契约测试（设计 §16.1/§16.4）。"""

from __future__ import annotations

import json
from pathlib import Path

from scripts import eval_corpus
from tests.eval.eval_schema_helpers import (
    assert_no_forbidden_content,
    load_schema,
    validate,
)

EVAL_DIR = Path(__file__).parents[2] / "eval"
MANIFEST_PATH = EVAL_DIR / "manifests" / "stage-c-recovery-execute-v1.json"
SOURCE_MANIFEST_PATH = EVAL_DIR / "manifests" / "quality-v2.json"
ANNOTATION_EXAMPLE_PATH = (
    EVAL_DIR / "annotations" / "stage-c-recovery-human-annotation-v1.example.json"
)

REQUIRED_PROBLEM_GROUPS = {
    "single_furniture_missing",
    "single_furniture_position_drift",
    "local_wireframe_or_material_artifact",
    "multiple_furniture_missing",
    "room_type_mismatch",
    "camera_perspective_drift",
    "opening_missing_added_or_drift",
    "blank_corrupt_or_provider_transient_failure",
    "bbox_overlaps_opening",
    "q3_timeout_invalid_or_low_confidence",
    "repair_improves_target_with_protected_drift",
}


def _load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def test_stage_c_execute_manifest_is_schema_valid_and_fixture_backed() -> None:
    manifest = _load(MANIFEST_PATH)
    source = _load(SOURCE_MANIFEST_PATH)

    validate(manifest, load_schema("stage-c-recovery-evaluation-v1"))
    assert_no_forbidden_content(manifest)
    assert manifest["source_eval_set"] == source["eval_set"]
    assert len(manifest["cases"]) == 18
    assert sum(case["outputs_per_case"] for case in manifest["cases"]) == 54
    assert {case["split"] for case in manifest["cases"]} == {"calibration", "holdout"}
    assert {case["strata"]["space_type"] for case in manifest["cases"]} == {
        "living_room",
        "bedroom",
        "second_bedroom",
        "kids_room",
        "study",
        "kitchen",
        "bathroom",
        "walk_in_closet",
    }
    assert set(manifest["required_problem_groups"]) == REQUIRED_PROBLEM_GROUPS

    source_by_case = {case["case_id"]: case for case in source["cases"]}
    for case in manifest["cases"]:
        source_case = source_by_case[case["case_id"]]
        assert case["fixture_path"] == f"fixtures/generated/{case['case_id']}.json"
        assert (EVAL_DIR / case["fixture_path"]).is_file()
        for field in ("alias", "scene_spec_hash", "strata", "split", "outputs_per_case"):
            assert case[field] == source_case[field]
        assert not case["scene_spec_hash"].startswith("PLACEHOLDER_")


def test_stage_c_execute_manifest_keeps_every_family_in_one_split() -> None:
    manifest = _load(MANIFEST_PATH)
    family_splits: dict[str, set[str]] = {}
    for case in manifest["cases"]:
        family = eval_corpus.family_of_case(case["case_id"])
        family_splits.setdefault(family, set()).add(case["split"])

    assert len(family_splits) == len(manifest["cases"])
    assert all(len(splits) == 1 for splits in family_splits.values())


def test_stage_c_blind_annotation_example_is_schema_valid_and_hides_action_identity() -> None:
    document = _load(ANNOTATION_EXAMPLE_PATH)

    validate(document, load_schema("stage-c-recovery-human-annotation-v1"))
    assert_no_forbidden_content(document)
    serialized = json.dumps(document, sort_keys=True)
    for forbidden in ("candidate", "asset", "action", "render_asset"):
        assert forbidden not in serialized

    record = document["records"][0]
    panel_ids = {panel["panel_id"] for panel in record["panels"]}
    assert len(panel_ids) == len(record["panels"])
    for rater in record["raters"]:
        label = rater["label"]
        assert {panel["panel_id"] for panel in label["panels"]} == panel_ids
        assert label["final_selection"] in panel_ids | {"none", "unknown", None}
    final = record["adjudication"]["final"]
    assert {panel["panel_id"] for panel in final["panels"]} == panel_ids
    assert final["final_selection"] in panel_ids | {"none", "unknown", None}


def test_stage_c_annotation_schema_allows_a_single_real_candidate_panel() -> None:
    document = _load(ANNOTATION_EXAMPLE_PATH)
    record = document["records"][0]
    panel_id = record["panels"][0]["panel_id"]
    for label_owner in [*record["raters"], record["adjudication"]]:
        label = label_owner["label"] if "label" in label_owner else label_owner["final"]
        label["panels"] = [label["panels"][0]]
        label["final_selection"] = panel_id
    record["panels"] = [record["panels"][0]]

    validate(document, load_schema("stage-c-recovery-human-annotation-v1"))
