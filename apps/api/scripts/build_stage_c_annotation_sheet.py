"""生成阶段 C 双盲评分表、分歧表与最终 annotation 文档。"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.db import models as db_models  # noqa: E402
from app.db.session import SessionLocal  # noqa: E402
from scripts import stage_c_annotation  # noqa: E402

DEFAULT_RATER_A = "rater-a"
DEFAULT_RATER_B = "rater-b"
DEFAULT_ADJUDICATOR = "lead-01"


def _load_json_object(path: Path) -> dict[str, Any]:
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise stage_c_annotation.StageCAnnotationError(f"无法读取 JSON: {path}") from error
    if not isinstance(document, dict):
        raise stage_c_annotation.StageCAnnotationError(f"JSON 顶层必须是对象: {path}")
    return document


def _write_csv(path: Path, fieldnames: tuple[str, ...], rows: list[dict[str, str]]) -> None:
    if path.exists():
        raise stage_c_annotation.StageCAnnotationError(f"拒绝覆盖已有文件: {path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames, extrasaction="raise")
        writer.writeheader()
        writer.writerows(rows)


def _read_csv(path: Path, expected_columns: tuple[str, ...]) -> list[dict[str, str]]:
    try:
        with path.open(newline="", encoding="utf-8") as handle:
            reader = csv.DictReader(handle)
            if tuple(reader.fieldnames or ()) != expected_columns:
                raise stage_c_annotation.StageCAnnotationError(
                    f"CSV 列契约不一致: {path}"
                )
            rows = list(reader)
            if any(None in row for row in rows):
                raise stage_c_annotation.StageCAnnotationError(f"CSV 存在多余单元格: {path}")
            return rows
    except OSError as error:
        raise stage_c_annotation.StageCAnnotationError(f"无法读取 CSV: {path}") from error


def _binding_records(bindings_document: dict[str, Any]) -> list[dict[str, Any]]:
    if bindings_document.get("schema_version") != "stage-c-recovery-run-bindings-v1":
        raise stage_c_annotation.StageCAnnotationError("bindings schema_version 不受支持")
    if bindings_document.get("split") not in {"calibration", "holdout"}:
        raise stage_c_annotation.StageCAnnotationError("bindings split 无效")
    records = bindings_document.get("bindings")
    if not isinstance(records, list) or not records:
        raise stage_c_annotation.StageCAnnotationError("bindings 不能为空")
    if not all(isinstance(record, dict) for record in records):
        raise stage_c_annotation.StageCAnnotationError("bindings record 无效")
    return records


def load_target_issue_groups(
    db_session: Session,
    *,
    blind_document: dict[str, Any],
    bindings_document: dict[str, Any],
) -> dict[tuple[str, str, int], str]:
    """从内部 scene 决策导出不含候选身份的目标问题组。"""
    if blind_document.get("eval_set") != bindings_document.get("eval_set"):
        raise stage_c_annotation.StageCAnnotationError("blind panels 与 bindings eval_set 不一致")
    if blind_document.get("split") != bindings_document.get("split"):
        raise stage_c_annotation.StageCAnnotationError("blind panels 与 bindings split 不一致")

    bindings = _binding_records(bindings_document)
    recovery_mode = bindings_document.get("recovery_mode")
    if not isinstance(recovery_mode, str) or not recovery_mode:
        raise stage_c_annotation.StageCAnnotationError("bindings 缺少 recovery_mode")

    scene_to_key: dict[str, tuple[str, str, int]] = {}
    for binding in bindings:
        scene_id = binding.get("render_scene_id")
        key = stage_c_annotation.blind_output_key(binding)
        if not isinstance(scene_id, str) or not scene_id:
            raise stage_c_annotation.StageCAnnotationError(f"binding 缺少 scene id: {key}")
        if scene_id in scene_to_key or key in scene_to_key.values():
            raise stage_c_annotation.StageCAnnotationError(f"binding 身份重复: {key}")
        scene_to_key[scene_id] = key

    decisions = db_session.scalars(
        select(db_models.RenderRecoveryDecision).where(
            db_models.RenderRecoveryDecision.render_scene_id.in_(scene_to_key),
            db_models.RenderRecoveryDecision.mode == recovery_mode,
        )
    ).all()
    decisions_by_scene: dict[str, list[db_models.RenderRecoveryDecision]] = {}
    for decision in decisions:
        decisions_by_scene.setdefault(decision.render_scene_id, []).append(decision)

    groups: dict[tuple[str, str, int], str] = {}
    for scene_id, key in scene_to_key.items():
        scene_decisions = decisions_by_scene.get(scene_id, [])
        if len(scene_decisions) != 1:
            raise stage_c_annotation.StageCAnnotationError(
                f"每个 binding 必须恰有一条 {recovery_mode} 恢复决策: {key}"
            )
        decision = scene_decisions[0]
        groups[key] = stage_c_annotation.target_issue_group(
            action=decision.action,
            reason_code=decision.reason_code,
            decision_json=decision.decision_json,
        )

    blind_keys = {
        stage_c_annotation.blind_output_key(record)
        for record in blind_document.get("records") or []
        if isinstance(record, dict)
    }
    if set(groups) != blind_keys:
        raise stage_c_annotation.StageCAnnotationError(
            "bindings/决策与 blind outputs 身份集合不一致"
        )
    return groups


def prepare(args: argparse.Namespace) -> None:
    blind_document = _load_json_object(Path(args.blind_panels))
    bindings_document = _load_json_object(Path(args.bindings))
    with SessionLocal() as db_session:
        groups = load_target_issue_groups(
            db_session,
            blind_document=blind_document,
            bindings_document=bindings_document,
        )
    output_dir = Path(args.out_dir)
    rater_a_rows = stage_c_annotation.annotation_sheet_rows(
        blind_document,
        target_issue_groups=groups,
        rater_alias=args.rater_a,
    )
    rater_b_rows = stage_c_annotation.annotation_sheet_rows(
        blind_document,
        target_issue_groups=groups,
        rater_alias=args.rater_b,
    )
    _write_csv(output_dir / f"{args.rater_a}.csv", stage_c_annotation.SHEET_COLUMNS, rater_a_rows)
    _write_csv(output_dir / f"{args.rater_b}.csv", stage_c_annotation.SHEET_COLUMNS, rater_b_rows)
    histogram = ", ".join(
        f"{group}={count}" for group, count in sorted(Counter(groups.values()).items())
    )
    print(
        f"[stage-c-annotation] prepared rows={len(rater_a_rows)} "
        f"raters={args.rater_a},{args.rater_b}; groups: {histogram}"
    )


def compare(args: argparse.Namespace) -> None:
    rater_a_rows = _read_csv(Path(args.rater_a_sheet), stage_c_annotation.SHEET_COLUMNS)
    rater_b_rows = _read_csv(Path(args.rater_b_sheet), stage_c_annotation.SHEET_COLUMNS)
    rows = stage_c_annotation.adjudication_sheet_rows(
        rater_a_rows,
        rater_b_rows,
        rater_a_alias=args.rater_a,
        rater_b_alias=args.rater_b,
        adjudicator_alias=args.adjudicator,
    )
    target = Path(args.adjudication_out)
    _write_csv(target, stage_c_annotation.ADJUDICATION_COLUMNS, rows)
    print(f"[stage-c-annotation] disagreements={len(rows)} -> {target}")


def finalize(args: argparse.Namespace) -> None:
    rater_a_rows = _read_csv(Path(args.rater_a_sheet), stage_c_annotation.SHEET_COLUMNS)
    rater_b_rows = _read_csv(Path(args.rater_b_sheet), stage_c_annotation.SHEET_COLUMNS)
    adjudication_rows = _read_csv(
        Path(args.adjudication_sheet),
        stage_c_annotation.ADJUDICATION_COLUMNS,
    )
    document = stage_c_annotation.final_annotation_document(
        rater_a_rows,
        rater_b_rows,
        adjudication_rows,
        rater_a_alias=args.rater_a,
        rater_b_alias=args.rater_b,
        adjudicator_alias=args.adjudicator,
    )
    target = Path(args.annotations_out)
    if target.exists():
        raise stage_c_annotation.StageCAnnotationError(f"拒绝覆盖已有文件: {target}")
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("x", encoding="utf-8") as handle:
        handle.write(json.dumps(document, ensure_ascii=False, indent=2, sort_keys=True) + "\n")
    print(f"[stage-c-annotation] finalized records={len(document['records'])} -> {target}")


def _aliases(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--rater-a", default=DEFAULT_RATER_A)
    parser.add_argument("--rater-b", default=DEFAULT_RATER_B)
    parser.add_argument("--adjudicator", default=DEFAULT_ADJUDICATOR)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="阶段 C calibration 双盲评分与仲裁")
    subparsers = parser.add_subparsers(dest="command", required=True)

    prepare_parser = subparsers.add_parser("prepare", help="生成两份独立空白评分表")
    prepare_parser.add_argument("--blind-panels", required=True)
    prepare_parser.add_argument("--bindings", required=True)
    prepare_parser.add_argument("--out-dir", required=True)
    _aliases(prepare_parser)
    prepare_parser.set_defaults(handler=prepare)

    compare_parser = subparsers.add_parser("compare", help="比较完整评分表并生成分歧表")
    compare_parser.add_argument("--rater-a-sheet", required=True)
    compare_parser.add_argument("--rater-b-sheet", required=True)
    compare_parser.add_argument("--adjudication-out", required=True)
    _aliases(compare_parser)
    compare_parser.set_defaults(handler=compare)

    finalize_parser = subparsers.add_parser("finalize", help="合并完整仲裁并生成 annotation")
    finalize_parser.add_argument("--rater-a-sheet", required=True)
    finalize_parser.add_argument("--rater-b-sheet", required=True)
    finalize_parser.add_argument("--adjudication-sheet", required=True)
    finalize_parser.add_argument("--annotations-out", required=True)
    _aliases(finalize_parser)
    finalize_parser.set_defaults(handler=finalize)
    return parser


def main() -> None:
    parser = _parser()
    args = parser.parse_args()
    try:
        args.handler(args)
    except stage_c_annotation.StageCAnnotationError as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
