from __future__ import annotations

import json
from copy import deepcopy
from types import SimpleNamespace

import pytest

from scripts import stage_c_annotation
from scripts.build_stage_c_annotation_sheet import load_target_issue_groups
from tests.eval.eval_schema_helpers import load_schema, validate


def _blind_document() -> dict:
    return {
        "schema_version": "stage-c-recovery-blind-panels-v1",
        "eval_set": "stage-c-recovery-execute-v1",
        "split": "calibration",
        "records": [
            {
                "case_id": "case-a",
                "output_ref": {"attempt_alias": "attempt-a", "output_index": 0},
                "split": "calibration",
                "strata": {"space_type": "living_room"},
                "panels": [
                    {
                        "panel_id": "panel-a1b2c3",
                        "image_file": "blind-panels/panel-a1b2c3.png",
                    },
                    {
                        "panel_id": "panel-d4e5f6",
                        "image_file": "blind-panels/panel-d4e5f6.png",
                    },
                ],
            },
            {
                "case_id": "case-b",
                "output_ref": {"attempt_alias": "attempt-b", "output_index": 1},
                "split": "calibration",
                "strata": {"space_type": "bedroom"},
                "panels": [
                    {
                        "panel_id": "panel-123abc",
                        "image_file": "blind-panels/panel-123abc.png",
                    }
                ],
            },
        ],
    }


def _groups() -> dict[tuple[str, str, int], str]:
    return {
        ("case-a", "attempt-a", 0): "single_furniture_missing",
        ("case-b", "attempt-b", 1): "no_blocking_issue",
    }


def _sheet(alias: str) -> list[dict[str, str]]:
    return stage_c_annotation.annotation_sheet_rows(
        _blind_document(),
        target_issue_groups=_groups(),
        rater_alias=alias,
    )


def _fill(rows: list[dict[str, str]]) -> list[dict[str, str]]:
    filled = deepcopy(rows)
    for row in filled:
        panel_ids: list[str] = []
        for index in range(1, stage_c_annotation.MAX_PANELS + 1):
            if panel_id := row[f"panel_{index}_id"]:
                panel_ids.append(panel_id)
                row[f"panel_{index}_deliverable"] = "1"
                row[f"panel_{index}_target_issue_improved"] = "1"
                row[f"panel_{index}_protected_region_drift"] = "0"
        row["final_selection"] = panel_ids[0]
    return filled


@pytest.mark.parametrize(
    ("action", "reason_code", "decision_json", "expected"),
    [
        ("ACCEPT_PRIMARY", "no_blocking_issue", {}, "no_blocking_issue"),
        (
            "GLOBAL_REGENERATE",
            "global_issue",
            {"issue_codes": ["quality_structure_furniture_missing"], "target_object_ids": ["a"]},
            "single_furniture_missing",
        ),
        (
            "GLOBAL_REGENERATE",
            "global_issue",
            {
                "issue_codes": ["quality_structure_furniture_missing"],
                "target_object_ids": ["a", "b"],
            },
            "multiple_furniture_missing",
        ),
        (
            "FAIL",
            "quality_vlm_response_invalid",
            {},
            "q3_timeout_invalid_or_low_confidence",
        ),
        (
            "GLOBAL_REGENERATE",
            "global_issue",
            {
                "issue_codes": [
                    "quality_structure_camera_drift",
                    "quality_structure_opening_missing",
                ]
            },
            "multiple_blocking_issues",
        ),
    ],
)
def test_target_issue_group_is_sanitized(
    action: str,
    reason_code: str,
    decision_json: dict,
    expected: str,
) -> None:
    assert (
        stage_c_annotation.target_issue_group(
            action=action,
            reason_code=reason_code,
            decision_json=decision_json,
        )
        == expected
    )


def test_annotation_sheets_are_separate_and_contain_only_blind_identity() -> None:
    rows_a = _sheet("rater-a")
    rows_b = _sheet("rater-b")

    assert len(rows_a) == len(rows_b) == 2
    assert {row["rater_alias"] for row in rows_a} == {"rater-a"}
    assert {row["rater_alias"] for row in rows_b} == {"rater-b"}
    assert rows_a[0]["panel_1_image"] == "blind-panels/panel-a1b2c3.png"
    serialized = json.dumps(rows_a, sort_keys=True)
    for forbidden in (
        "render_scene_id",
        "render_asset_id",
        "candidate",
        "provider_request",
        "reveal-map",
    ):
        assert forbidden not in serialized


def test_equal_complete_ratings_build_schema_valid_document() -> None:
    document = stage_c_annotation.final_annotation_document(
        _fill(_sheet("rater-a")),
        _fill(_sheet("rater-b")),
        [],
        rater_a_alias="rater-a",
        rater_b_alias="rater-b",
        adjudicator_alias="lead-01",
    )

    validate(document, load_schema("stage-c-recovery-human-annotation-v1"))
    assert len(document["records"]) == 2
    assert {record["adjudication"]["status"] for record in document["records"]} == {"agree"}


def test_disagreement_requires_complete_adjudication_row() -> None:
    rows_a = _fill(_sheet("rater-a"))
    rows_b = _fill(_sheet("rater-b"))
    rows_b[0]["panel_1_deliverable"] = "0"
    adjudication_rows = stage_c_annotation.adjudication_sheet_rows(
        rows_a,
        rows_b,
        rater_a_alias="rater-a",
        rater_b_alias="rater-b",
        adjudicator_alias="lead-01",
    )

    assert len(adjudication_rows) == 1
    assert adjudication_rows[0]["disagreement_fields"] == "panel-a1b2c3:deliverable"
    assert adjudication_rows[0]["rater_alias"] == "lead-01"
    with pytest.raises(stage_c_annotation.StageCAnnotationError, match="必须显式填写"):
        stage_c_annotation.final_annotation_document(
            rows_a,
            rows_b,
            adjudication_rows,
            rater_a_alias="rater-a",
            rater_b_alias="rater-b",
            adjudicator_alias="lead-01",
        )

    final_rows = _fill(adjudication_rows)
    final_rows[0]["note"] = "完整复核后采用 panel 1"
    document = stage_c_annotation.final_annotation_document(
        rows_a,
        rows_b,
        final_rows,
        rater_a_alias="rater-a",
        rater_b_alias="rater-b",
        adjudicator_alias="lead-01",
    )
    validate(document, load_schema("stage-c-recovery-human-annotation-v1"))
    adjudication = document["records"][0]["adjudication"]
    assert adjudication["status"] == "adjudicated"
    assert adjudication["adjudicator_alias"] == "lead-01"


def test_missing_rating_and_invalid_selection_fail_closed() -> None:
    rows_a = _fill(_sheet("rater-a"))
    rows_a[0]["panel_1_deliverable"] = ""
    with pytest.raises(stage_c_annotation.StageCAnnotationError, match="必须显式填写"):
        stage_c_annotation.adjudication_sheet_rows(
            rows_a,
            _fill(_sheet("rater-b")),
            rater_a_alias="rater-a",
            rater_b_alias="rater-b",
            adjudicator_alias="lead-01",
        )

    rows_a = _fill(_sheet("rater-a"))
    rows_a[0]["final_selection"] = "panel-ffffff"
    with pytest.raises(stage_c_annotation.StageCAnnotationError, match="final_selection"):
        stage_c_annotation.adjudication_sheet_rows(
            rows_a,
            _fill(_sheet("rater-b")),
            rater_a_alias="rater-a",
            rater_b_alias="rater-b",
            adjudicator_alias="lead-01",
        )


def test_sheet_order_and_blind_identity_drift_fail_closed() -> None:
    rows_a = _fill(_sheet("rater-a"))
    rows_b = list(reversed(_fill(_sheet("rater-b"))))
    with pytest.raises(stage_c_annotation.StageCAnnotationError, match="行顺序漂移"):
        stage_c_annotation.adjudication_sheet_rows(
            rows_a,
            rows_b,
            rater_a_alias="rater-a",
            rater_b_alias="rater-b",
            adjudicator_alias="lead-01",
        )

    rows_b = _fill(_sheet("rater-b"))
    rows_b[0]["target_issue_group"] = "changed"
    with pytest.raises(stage_c_annotation.StageCAnnotationError, match="身份指纹"):
        stage_c_annotation.adjudication_sheet_rows(
            rows_a,
            rows_b,
            rater_a_alias="rater-a",
            rater_b_alias="rater-b",
            adjudicator_alias="lead-01",
        )

    rows_a[0]["target_issue_group"] = "changed"
    with pytest.raises(stage_c_annotation.StageCAnnotationError, match="身份指纹"):
        stage_c_annotation.adjudication_sheet_rows(
            rows_a,
            rows_b,
            rater_a_alias="rater-a",
            rater_b_alias="rater-b",
            adjudicator_alias="lead-01",
        )


class _FakeScalars:
    def __init__(self, decisions: list[SimpleNamespace]) -> None:
        self._decisions = decisions

    def all(self) -> list[SimpleNamespace]:
        return self._decisions


class _FakeSession:
    def __init__(self, decisions: list[SimpleNamespace]) -> None:
        self._decisions = decisions

    def scalars(self, _statement: object) -> _FakeScalars:
        return _FakeScalars(self._decisions)


def test_bindings_export_only_safe_target_issue_groups() -> None:
    bindings = {
        "schema_version": "stage-c-recovery-run-bindings-v1",
        "eval_set": "stage-c-recovery-execute-v1",
        "split": "calibration",
        "recovery_mode": "execute",
        "bindings": [
            {
                "case_id": "case-a",
                "output_ref": {"attempt_alias": "attempt-a", "output_index": 0},
                "render_scene_id": "scene-a",
            },
            {
                "case_id": "case-b",
                "output_ref": {"attempt_alias": "attempt-b", "output_index": 1},
                "render_scene_id": "scene-b",
            },
        ],
    }
    decisions = [
        SimpleNamespace(
            render_scene_id="scene-a",
            action="GLOBAL_REGENERATE",
            reason_code="global_issue",
            decision_json={"issue_codes": ["quality_structure_furniture_missing"]},
        ),
        SimpleNamespace(
            render_scene_id="scene-b",
            action="ACCEPT_PRIMARY",
            reason_code="no_blocking_issue",
            decision_json={},
        ),
    ]

    groups = load_target_issue_groups(
        _FakeSession(decisions),  # type: ignore[arg-type]
        blind_document=_blind_document(),
        bindings_document=bindings,
    )

    assert groups == _groups()
