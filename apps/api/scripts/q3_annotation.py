"""Q3 双评分员标注与仲裁的纯函数。

人工语义标签和 VLM 预测严格分离：本模块只产出可审计的人类事实，避免
校准阶段把模型输出回填成真值。所有引用均使用评测 alias，不出现生产主键。
"""

from __future__ import annotations

from typing import Any

Q3_LABEL_FIELDS = (
    "room_type_match",
    "visible_opening_recall",
    "unexpected_opening_count",
    "opening_position_match",
    "core_furniture_recall",
    "furniture_position_match",
    "camera_composition_match",
    "wireframe_or_placeholder_detected",
    "severe_structure_drift",
    "aesthetic_score",
    "decision",
)
Q3_BOOL_FIELDS = frozenset(
    {
        "room_type_match",
        "opening_position_match",
        "furniture_position_match",
        "camera_composition_match",
        "wireframe_or_placeholder_detected",
        "severe_structure_drift",
    }
)
Q3_RATIO_FIELDS = frozenset(
    {"visible_opening_recall", "core_furniture_recall", "aesthetic_score"}
)
Q3_SCORE_COLUMNS = [
    "eval_set", "case_id", "attempt_alias", "output_index", "split",
    "space_type", "layout_shape", "camera", "occlusion", "style", "aspect",
    *[f"{field}_{suffix}" for suffix in ("a", "b", "final") for field in Q3_LABEL_FIELDS],
    "note",
]


def q3_annotation_sheet_rows(
    manifest: dict[str, Any], *, attempt_alias: str
) -> list[dict[str, Any]]:
    """从 B1 manifest 生成 Q3 标注表；split/strata 随行固化，杜绝人工串集。"""
    rows: list[dict[str, Any]] = []
    for case in manifest["cases"]:
        strata = case["strata"]
        for output_index in range(case["outputs_per_case"]):
            rows.append(
                {
                    "eval_set": manifest["eval_set"],
                    "case_id": case["case_id"],
                    "attempt_alias": attempt_alias,
                    "output_index": output_index,
                    "split": case["split"],
                    **strata,
                    "note": "",
                }
            )
    return rows


def _bool_cell(value: object) -> bool | None:
    text = str(value or "").strip().lower()
    if text in {"1", "true", "yes", "y"}:
        return True
    if text in {"0", "false", "no", "n"}:
        return False
    return None


def _ratio_cell(value: object) -> float | None:
    text = str(value or "").strip()
    if not text:
        return None
    try:
        parsed = float(text)
    except ValueError:
        return None
    return parsed if 0 <= parsed <= 1 else None


def _count_cell(value: object) -> int | None:
    text = str(value or "").strip()
    if not text:
        return None
    try:
        parsed = int(text)
    except ValueError:
        return None
    return parsed if parsed >= 0 else None


def _decision_cell(value: object) -> str | None:
    text = str(value or "").strip().upper()
    return text if text in {"PASS", "FAIL", "UNKNOWN"} else None


def _label_from_row(row: dict[str, Any], suffix: str) -> dict[str, Any]:
    label: dict[str, Any] = {}
    for field in Q3_LABEL_FIELDS:
        value = row.get(f"{field}_{suffix}")
        if field in Q3_BOOL_FIELDS:
            label[field] = _bool_cell(value)
        elif field in Q3_RATIO_FIELDS:
            label[field] = _ratio_cell(value)
        elif field == "unexpected_opening_count":
            label[field] = _count_cell(value)
        else:
            label[field] = _decision_cell(value)
    if any(label[field] is None for field in Q3_LABEL_FIELDS):
        label["decision"] = "UNKNOWN"
    return label


def _complete(label: dict[str, Any]) -> bool:
    return label["decision"] in {"PASS", "FAIL"} and all(
        label[field] is not None for field in Q3_LABEL_FIELDS if field != "decision"
    )


def adjudicate_q3_annotation_rows(
    rows: list[dict[str, Any]],
    *,
    rater_alias_a: str,
    rater_alias_b: str,
    adjudicator_alias: str | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Q3 表格转双评分员事实；任一缺格不是共识，必须仲裁或保留 UNKNOWN。"""
    records: list[dict[str, Any]] = []
    disagreements: list[dict[str, Any]] = []
    for row in rows:
        label_a = _label_from_row(row, "a")
        label_b = _label_from_row(row, "b")
        agree = _complete(label_a) and label_a == label_b
        final = label_a if agree else _label_from_row(row, "final")
        if not _complete(final):
            final = {**final, "decision": "UNKNOWN"}
        if not agree:
            disagreements.append(row)
        record: dict[str, Any] = {
            "case_id": row["case_id"],
            "output_ref": {
                "attempt_alias": row["attempt_alias"],
                "output_index": int(row["output_index"]),
            },
            "split": row["split"],
            "strata": {
                key: str(row[key])
                for key in ("space_type", "layout_shape", "camera", "occlusion", "style", "aspect")
                if str(row.get(key, "")).strip()
            },
            "raters": [
                {"rater_alias": rater_alias_a, "label": label_a},
                {"rater_alias": rater_alias_b, "label": label_b},
            ],
            "adjudication": {
                "status": "agree" if agree else "adjudicated",
                "final": final,
            },
        }
        if not agree:
            record["adjudication"]["adjudicator_alias"] = adjudicator_alias or "unknown"
        note = str(row.get("note") or "").strip()
        if note:
            record["adjudication"]["note"] = note
        records.append(record)
    return records, disagreements


def q3_annotation_document(records: list[dict[str, Any]], *, eval_set: str) -> dict[str, Any]:
    return {
        "schema_version": "q3-human-annotation-v1",
        "eval_set": eval_set,
        "records": records,
    }
