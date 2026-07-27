"""阶段 C 双盲评分表、分歧仲裁与定稿的纯数据逻辑。"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from typing import Any

MAX_PANELS = 3
PANEL_ID_PATTERN = re.compile(r"^panel-[a-z0-9]{6}$")
TRISTATE_FIELDS = (
    "deliverable",
    "target_issue_improved",
    "protected_region_drift",
)
IDENTITY_COLUMNS = (
    "row_number",
    "eval_set",
    "split",
    "case_id",
    "attempt_alias",
    "output_index",
    "strata_json",
    "target_issue_group",
    "identity_hash",
    "rater_alias",
)
PANEL_COLUMNS = tuple(
    column
    for index in range(1, MAX_PANELS + 1)
    for column in (
        f"panel_{index}_id",
        f"panel_{index}_image",
        *(f"panel_{index}_{field}" for field in TRISTATE_FIELDS),
    )
)
SHEET_COLUMNS = (*IDENTITY_COLUMNS, *PANEL_COLUMNS, "final_selection", "note")
ADJUDICATION_COLUMNS = (
    *SHEET_COLUMNS,
    "disagreement_fields",
    "rater_a_label_json",
    "rater_b_label_json",
)


class StageCAnnotationError(ValueError):
    """盲评输入、评分或仲裁未满足冻结契约。"""


@dataclass(frozen=True)
class ParsedRating:
    key: tuple[str, str, int]
    row_number: int
    eval_set: str
    split: str
    case_id: str
    attempt_alias: str
    output_index: int
    strata: dict[str, str]
    target_issue_group: str
    panels: tuple[dict[str, str], ...]
    rater_alias: str
    label: dict[str, Any]
    note: str


def target_issue_group(*, action: str, reason_code: str, decision_json: dict[str, Any]) -> str:
    """把恢复决策压缩成不暴露候选身份的评分目标。"""
    if not isinstance(decision_json, dict):
        raise StageCAnnotationError("恢复决策 decision_json 必须是对象")
    issues = tuple(str(code) for code in decision_json.get("issue_codes") or ())
    target_count = len(decision_json.get("target_object_ids") or ())
    if reason_code == "no_blocking_issue":
        return "no_blocking_issue"
    if "quality_vlm" in reason_code or any("quality_vlm" in code for code in issues):
        return "q3_timeout_invalid_or_low_confidence"
    if len(issues) > 1:
        return "multiple_blocking_issues"
    issue = issues[0] if issues else ""
    if "furniture_missing" in issue:
        return "multiple_furniture_missing" if target_count > 1 else "single_furniture_missing"
    if "furniture_position" in issue:
        return "single_furniture_position_drift"
    if "room_type" in issue:
        return "room_type_mismatch"
    if "camera" in issue or "perspective" in issue:
        return "camera_perspective_drift"
    if "opening" in issue:
        return "opening_missing_added_or_drift"
    if "wireframe" in issue or "material" in issue:
        return "local_wireframe_or_material_artifact"
    if "bbox" in issue:
        return "bbox_overlaps_opening"
    if any(token in issue for token in ("blank", "corrupt", "provider", "decode")):
        return "blank_corrupt_or_provider_transient_failure"
    if "severe_drift" in issue:
        return "global_structure_drift"
    if action == "ACCEPT_PRIMARY" and reason_code == "local_issue_primary_deliverable":
        return "single_local_issue_primary_deliverable"
    raise StageCAnnotationError(
        f"未冻结的问题组映射: action={action!r}, reason={reason_code!r}, issues={issues!r}"
    )


def blind_output_key(record: dict[str, Any]) -> tuple[str, str, int]:
    output_ref = record.get("output_ref")
    if not isinstance(output_ref, dict):
        raise StageCAnnotationError("盲评记录缺少 output_ref")
    case_id = record.get("case_id")
    attempt_alias = output_ref.get("attempt_alias")
    output_index = output_ref.get("output_index")
    if not isinstance(case_id, str) or not isinstance(attempt_alias, str):
        raise StageCAnnotationError("盲评记录输出身份无效")
    if not isinstance(output_index, int) or output_index < 0:
        raise StageCAnnotationError("盲评记录 output_index 无效")
    return case_id, attempt_alias, output_index


def annotation_sheet_rows(
    blind_document: dict[str, Any],
    *,
    target_issue_groups: dict[tuple[str, str, int], str],
    rater_alias: str,
) -> list[dict[str, str]]:
    if blind_document.get("schema_version") != "stage-c-recovery-blind-panels-v1":
        raise StageCAnnotationError("blind panels schema_version 不受支持")
    eval_set = blind_document.get("eval_set")
    split = blind_document.get("split")
    records = blind_document.get("records")
    if not isinstance(eval_set, str) or split not in {"calibration", "holdout"}:
        raise StageCAnnotationError("blind panels eval_set/split 无效")
    if not isinstance(records, list) or not records:
        raise StageCAnnotationError("blind panels records 不能为空")
    if not rater_alias:
        raise StageCAnnotationError("rater alias 不能为空")

    rows: list[dict[str, str]] = []
    seen: set[tuple[str, str, int]] = set()
    for row_number, record in enumerate(records, start=1):
        if not isinstance(record, dict):
            raise StageCAnnotationError("blind panels record 无效")
        key = blind_output_key(record)
        if key in seen:
            raise StageCAnnotationError(f"blind panels 输出身份重复: {key}")
        seen.add(key)
        if record.get("split") != split:
            raise StageCAnnotationError(f"blind panels record split 漂移: {key}")
        strata = record.get("strata")
        panels = record.get("panels")
        if not isinstance(strata, dict) or not all(
            isinstance(name, str) and isinstance(value, str) for name, value in strata.items()
        ):
            raise StageCAnnotationError(f"blind panels strata 无效: {key}")
        if not isinstance(panels, list) or not 1 <= len(panels) <= MAX_PANELS:
            raise StageCAnnotationError(f"blind panels 数量无效: {key}")
        target_group = target_issue_groups.get(key)
        if not isinstance(target_group, str) or not target_group:
            raise StageCAnnotationError(f"缺少安全 target_issue_group: {key}")
        row = {column: "" for column in SHEET_COLUMNS}
        row.update(
            {
                "eval_set": eval_set,
                "row_number": str(row_number),
                "split": split,
                "case_id": key[0],
                "attempt_alias": key[1],
                "output_index": str(key[2]),
                "strata_json": json.dumps(strata, ensure_ascii=False, sort_keys=True),
                "target_issue_group": target_group,
                "rater_alias": rater_alias,
            }
        )
        panel_ids: set[str] = set()
        for index, panel in enumerate(panels, start=1):
            if not isinstance(panel, dict):
                raise StageCAnnotationError(f"blind panel 无效: {key}")
            panel_id = panel.get("panel_id")
            image_file = panel.get("image_file")
            if (
                not isinstance(panel_id, str)
                or not PANEL_ID_PATTERN.fullmatch(panel_id)
                or panel_id in panel_ids
                or not isinstance(image_file, str)
                or not image_file.startswith(f"blind-panels/{panel_id}.")
                or ".." in image_file
            ):
                raise StageCAnnotationError(f"blind panel 身份或图片路径无效: {key}")
            panel_ids.add(panel_id)
            row[f"panel_{index}_id"] = panel_id
            row[f"panel_{index}_image"] = image_file
        row["identity_hash"] = _identity_hash(
            row_number=row_number,
            eval_set=eval_set,
            split=split,
            key=key,
            strata=strata,
            target_issue_group=target_group,
            panels=[
                {
                    "panel_id": row[f"panel_{index}_id"],
                    "image_file": row[f"panel_{index}_image"],
                }
                for index in range(1, len(panels) + 1)
            ],
        )
        rows.append(row)
    if set(target_issue_groups) != seen:
        raise StageCAnnotationError("target issue brief 与 blind outputs 身份集合不一致")
    return rows


def parse_rating_rows(
    rows: list[dict[str, str]], *, expected_alias: str
) -> dict[tuple[str, str, int], ParsedRating]:
    if not rows:
        raise StageCAnnotationError(f"{expected_alias} 评分表为空")
    parsed: dict[tuple[str, str, int], ParsedRating] = {}
    for expected_row_number, row in enumerate(rows, start=1):
        alias = _required_text(row, "rater_alias")
        if alias != expected_alias:
            raise StageCAnnotationError(f"评分表 alias={alias!r}，期望 {expected_alias!r}")
        case_id = _required_text(row, "case_id")
        attempt_alias = _required_text(row, "attempt_alias")
        try:
            output_index = int(_required_text(row, "output_index"))
        except ValueError as error:
            raise StageCAnnotationError("output_index 必须是非负整数") from error
        if output_index < 0:
            raise StageCAnnotationError("output_index 必须是非负整数")
        try:
            row_number = int(_required_text(row, "row_number"))
        except ValueError as error:
            raise StageCAnnotationError("row_number 必须是正整数") from error
        if row_number != expected_row_number:
            raise StageCAnnotationError(
                f"评分表行顺序漂移: row_number={row_number}, expected={expected_row_number}"
            )
        key = case_id, attempt_alias, output_index
        if key in parsed:
            raise StageCAnnotationError(f"评分表输出身份重复: {key}")
        try:
            strata = json.loads(_required_text(row, "strata_json"))
        except json.JSONDecodeError as error:
            raise StageCAnnotationError(f"strata_json 无效: {key}") from error
        if not isinstance(strata, dict) or not all(
            isinstance(name, str) and isinstance(value, str) for name, value in strata.items()
        ):
            raise StageCAnnotationError(f"strata_json 无效: {key}")
        panels: list[dict[str, str]] = []
        panel_labels: list[dict[str, Any]] = []
        encountered_empty = False
        for index in range(1, MAX_PANELS + 1):
            panel_id = str(row.get(f"panel_{index}_id") or "").strip()
            image_file = str(row.get(f"panel_{index}_image") or "").strip()
            rating_values = [
                str(row.get(f"panel_{index}_{field}") or "").strip()
                for field in TRISTATE_FIELDS
            ]
            if not panel_id:
                encountered_empty = True
                if image_file or any(rating_values):
                    raise StageCAnnotationError(f"空 panel 槽位不得填写图片或评分: {key}")
                continue
            if encountered_empty:
                raise StageCAnnotationError(f"panel 槽位必须连续: {key}")
            if not PANEL_ID_PATTERN.fullmatch(panel_id) or not image_file.startswith(
                f"blind-panels/{panel_id}."
            ) or ".." in image_file:
                raise StageCAnnotationError(f"panel 身份或图片路径无效: {key}")
            if panel_id in {panel["panel_id"] for panel in panels}:
                raise StageCAnnotationError(f"panel 重复: {key}")
            panels.append({"panel_id": panel_id, "image_file": image_file})
            panel_labels.append(
                {
                    "panel_id": panel_id,
                    **{
                        field: _parse_tristate(row.get(f"panel_{index}_{field}"), key, field)
                        for field in TRISTATE_FIELDS
                    },
                }
            )
        if not panels:
            raise StageCAnnotationError(f"评分表没有 panel: {key}")
        final_selection = _required_text(row, "final_selection")
        allowed_selection = {panel["panel_id"] for panel in panels} | {"none", "unknown"}
        if final_selection not in allowed_selection:
            raise StageCAnnotationError(f"final_selection 不属于当前 panel/none/unknown: {key}")
        expected_hash = _identity_hash(
            row_number=row_number,
            eval_set=_required_text(row, "eval_set"),
            split=_required_text(row, "split"),
            key=key,
            strata=strata,
            target_issue_group=_required_text(row, "target_issue_group"),
            panels=panels,
        )
        if _required_text(row, "identity_hash") != expected_hash:
            raise StageCAnnotationError(f"评分表安全身份指纹不匹配: {key}")
        parsed[key] = ParsedRating(
            key=key,
            row_number=row_number,
            eval_set=_required_text(row, "eval_set"),
            split=_required_text(row, "split"),
            case_id=case_id,
            attempt_alias=attempt_alias,
            output_index=output_index,
            strata=dict(strata),
            target_issue_group=_required_text(row, "target_issue_group"),
            panels=tuple(panels),
            rater_alias=alias,
            label={"panels": panel_labels, "final_selection": final_selection},
            note=str(row.get("note") or "").strip(),
        )
    return parsed


def adjudication_sheet_rows(
    rater_a_rows: list[dict[str, str]],
    rater_b_rows: list[dict[str, str]],
    *,
    rater_a_alias: str,
    rater_b_alias: str,
    adjudicator_alias: str,
) -> list[dict[str, str]]:
    _assert_role_aliases(rater_a_alias, rater_b_alias, adjudicator_alias)
    pairs = _paired_ratings(
        rater_a_rows,
        rater_b_rows,
        rater_a_alias=rater_a_alias,
        rater_b_alias=rater_b_alias,
    )
    rows: list[dict[str, str]] = []
    for rating_a, rating_b in pairs:
        if rating_a.label == rating_b.label:
            continue
        row = _blank_row_from_rating(rating_a, rater_alias=adjudicator_alias)
        row.update(
            {
                "disagreement_fields": ",".join(_disagreement_fields(rating_a, rating_b)),
                "rater_a_label_json": json.dumps(rating_a.label, sort_keys=True),
                "rater_b_label_json": json.dumps(rating_b.label, sort_keys=True),
            }
        )
        rows.append(row)
    return rows


def final_annotation_document(
    rater_a_rows: list[dict[str, str]],
    rater_b_rows: list[dict[str, str]],
    adjudication_rows: list[dict[str, str]],
    *,
    rater_a_alias: str,
    rater_b_alias: str,
    adjudicator_alias: str,
) -> dict[str, Any]:
    _assert_role_aliases(rater_a_alias, rater_b_alias, adjudicator_alias)
    pairs = _paired_ratings(
        rater_a_rows,
        rater_b_rows,
        rater_a_alias=rater_a_alias,
        rater_b_alias=rater_b_alias,
    )
    adjudicated = (
        parse_rating_rows(adjudication_rows, expected_alias=adjudicator_alias)
        if adjudication_rows
        else {}
    )
    disagreement_keys = {
        rating_a.key for rating_a, rating_b in pairs if rating_a.label != rating_b.label
    }
    if set(adjudicated) != disagreement_keys:
        raise StageCAnnotationError(
            "仲裁表身份集合必须与评分分歧集合完全一致: "
            f"missing={sorted(disagreement_keys - set(adjudicated))}, "
            f"extra={sorted(set(adjudicated) - disagreement_keys)}"
        )
    records: list[dict[str, Any]] = []
    eval_sets: set[str] = set()
    for rating_a, rating_b in pairs:
        eval_sets.add(rating_a.eval_set)
        panel_refs = [{"panel_id": panel["panel_id"]} for panel in rating_a.panels]
        record: dict[str, Any] = {
            "case_id": rating_a.case_id,
            "output_ref": {
                "attempt_alias": rating_a.attempt_alias,
                "output_index": rating_a.output_index,
            },
            "split": rating_a.split,
            "strata": rating_a.strata,
            "target_issue_group": rating_a.target_issue_group,
            "panels": panel_refs,
            "raters": [
                {"rater_alias": rating_a.rater_alias, "label": rating_a.label},
                {"rater_alias": rating_b.rater_alias, "label": rating_b.label},
            ],
        }
        if rating_a.label == rating_b.label:
            record["adjudication"] = {"status": "agree", "final": rating_a.label}
        else:
            final = adjudicated[rating_a.key]
            _assert_same_blind_identity(rating_a, final)
            adjudication: dict[str, Any] = {
                "status": "adjudicated",
                "final": final.label,
                "adjudicator_alias": adjudicator_alias,
            }
            if final.note:
                adjudication["note"] = final.note
            record["adjudication"] = adjudication
        records.append(record)
    if len(eval_sets) != 1:
        raise StageCAnnotationError(f"评分表 eval_set 不唯一: {sorted(eval_sets)}")
    return {
        "schema_version": "stage-c-recovery-human-annotation-v1",
        "eval_set": next(iter(eval_sets)),
        "records": records,
    }


def _paired_ratings(
    rater_a_rows: list[dict[str, str]],
    rater_b_rows: list[dict[str, str]],
    *,
    rater_a_alias: str,
    rater_b_alias: str,
) -> list[tuple[ParsedRating, ParsedRating]]:
    if not rater_a_alias or not rater_b_alias or rater_a_alias == rater_b_alias:
        raise StageCAnnotationError("两名评分员必须使用不同的非空 alias")
    parsed_a = parse_rating_rows(rater_a_rows, expected_alias=rater_a_alias)
    parsed_b = parse_rating_rows(rater_b_rows, expected_alias=rater_b_alias)
    if list(parsed_a) != list(parsed_b):
        raise StageCAnnotationError("两份评分表输出身份或顺序不一致")
    pairs: list[tuple[ParsedRating, ParsedRating]] = []
    for key in parsed_a:
        rating_a = parsed_a[key]
        rating_b = parsed_b[key]
        _assert_same_blind_identity(rating_a, rating_b)
        pairs.append((rating_a, rating_b))
    return pairs


def _assert_role_aliases(
    rater_a_alias: str,
    rater_b_alias: str,
    adjudicator_alias: str,
) -> None:
    aliases = {rater_a_alias, rater_b_alias, adjudicator_alias}
    if not all(aliases) or len(aliases) != 3:
        raise StageCAnnotationError("两名评分员与仲裁员必须使用三个不同的非空 alias")


def _assert_same_blind_identity(left: ParsedRating, right: ParsedRating) -> None:
    left_identity = (
        left.row_number,
        left.eval_set,
        left.split,
        left.key,
        left.strata,
        left.target_issue_group,
        left.panels,
    )
    right_identity = (
        right.row_number,
        right.eval_set,
        right.split,
        right.key,
        right.strata,
        right.target_issue_group,
        right.panels,
    )
    if left_identity != right_identity:
        raise StageCAnnotationError(f"评分表盲评身份或 panel 漂移: {left.key}")


def _blank_row_from_rating(rating: ParsedRating, *, rater_alias: str) -> dict[str, str]:
    row = {column: "" for column in ADJUDICATION_COLUMNS}
    row.update(
        {
            "eval_set": rating.eval_set,
            "row_number": str(rating.row_number),
            "split": rating.split,
            "case_id": rating.case_id,
            "attempt_alias": rating.attempt_alias,
            "output_index": str(rating.output_index),
            "strata_json": json.dumps(rating.strata, ensure_ascii=False, sort_keys=True),
            "target_issue_group": rating.target_issue_group,
            "identity_hash": _identity_hash(
                row_number=rating.row_number,
                eval_set=rating.eval_set,
                split=rating.split,
                key=rating.key,
                strata=rating.strata,
                target_issue_group=rating.target_issue_group,
                panels=list(rating.panels),
            ),
            "rater_alias": rater_alias,
        }
    )
    for index, panel in enumerate(rating.panels, start=1):
        row[f"panel_{index}_id"] = panel["panel_id"]
        row[f"panel_{index}_image"] = panel["image_file"]
    return row


def _disagreement_fields(left: ParsedRating, right: ParsedRating) -> list[str]:
    fields: list[str] = []
    for left_panel, right_panel in zip(left.label["panels"], right.label["panels"], strict=True):
        for field in TRISTATE_FIELDS:
            if left_panel[field] != right_panel[field]:
                fields.append(f"{left_panel['panel_id']}:{field}")
    if left.label["final_selection"] != right.label["final_selection"]:
        fields.append("final_selection")
    return fields


def _parse_tristate(value: Any, key: tuple[str, str, int], field: str) -> bool | None:
    normalized = str(value or "").strip().lower()
    if normalized == "1":
        return True
    if normalized == "0":
        return False
    if normalized == "unknown":
        return None
    raise StageCAnnotationError(f"{key} 的 {field} 必须显式填写 1/0/unknown")


def _required_text(row: dict[str, str], column: str) -> str:
    value = str(row.get(column) or "").strip()
    if not value:
        raise StageCAnnotationError(f"评分表缺少 {column}")
    return value


def _identity_hash(
    *,
    row_number: int,
    eval_set: str,
    split: str,
    key: tuple[str, str, int],
    strata: dict[str, str],
    target_issue_group: str,
    panels: list[dict[str, str]],
) -> str:
    document = {
        "row_number": row_number,
        "eval_set": eval_set,
        "split": split,
        "case_id": key[0],
        "attempt_alias": key[1],
        "output_index": key[2],
        "strata": strata,
        "target_issue_group": target_issue_group,
        "panels": panels,
    }
    payload = json.dumps(
        document,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode()
    return hashlib.sha256(payload).hexdigest()
