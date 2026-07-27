"""导出阶段 C calibration 脱敏逐例失败归因报告。"""

from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.db import models as db_models  # noqa: E402
from app.db.session import SessionLocal  # noqa: E402
from scripts import stage_c_recovery_audit, stage_c_recovery_scoring  # noqa: E402
from scripts.score_stage_c_recovery_calibration import (  # noqa: E402
    _load_json,
    _verify_hash,
)


def export_quality_evidence(
    db_session: Session,
    *,
    bindings: dict[str, Any],
    reveal_map: dict[str, Any],
) -> dict[stage_c_recovery_scoring.OutputKey, dict[str, Any]]:
    binding_records = bindings.get("bindings")
    reveal_records = reveal_map.get("records")
    if not isinstance(binding_records, list) or not isinstance(reveal_records, list):
        raise stage_c_recovery_audit.StageCRecoveryAuditError(
            "bindings/reveal records 无效"
        )
    binding_keys = [stage_c_recovery_scoring.output_key(record) for record in binding_records]
    reveal_keys = [stage_c_recovery_scoring.output_key(record) for record in reveal_records]
    if binding_keys != reveal_keys:
        raise stage_c_recovery_audit.StageCRecoveryAuditError(
            "bindings/reveal 输出身份或顺序不一致"
        )

    key_by_scene: dict[str, stage_c_recovery_scoring.OutputKey] = {}
    panel_by_asset: dict[str, tuple[stage_c_recovery_scoring.OutputKey, str]] = {}
    scene_status_by_key: dict[stage_c_recovery_scoring.OutputKey, str] = {}
    for key, binding, reveal in zip(binding_keys, binding_records, reveal_records, strict=True):
        scene_id = binding.get("render_scene_id")
        scene_status = binding.get("scene_status")
        if (
            not isinstance(scene_id, str)
            or not scene_id
            or scene_id in key_by_scene
            or scene_status not in {"SUCCEEDED", "FAILED"}
        ):
            raise stage_c_recovery_audit.StageCRecoveryAuditError(
                f"binding scene 身份或状态无效: {key}"
            )
        key_by_scene[scene_id] = key
        scene_status_by_key[key] = scene_status
        panels = reveal.get("panels")
        if not isinstance(panels, list) or not panels:
            raise stage_c_recovery_audit.StageCRecoveryAuditError(
                f"reveal panels 为空: {key}"
            )
        for panel in panels:
            asset_id = panel.get("render_asset_id")
            panel_id = panel.get("panel_id")
            if (
                not isinstance(asset_id, str)
                or not asset_id
                or asset_id in panel_by_asset
                or not isinstance(panel_id, str)
                or not panel_id
            ):
                raise stage_c_recovery_audit.StageCRecoveryAuditError(
                    f"reveal asset/panel 身份无效或重复: {key}"
                )
            panel_by_asset[asset_id] = key, panel_id

    scene_ids = list(key_by_scene)
    asset_ids = list(panel_by_asset)
    reports = db_session.scalars(
        select(db_models.RenderQualityReport).where(
            db_models.RenderQualityReport.render_scene_id.in_(scene_ids),
            db_models.RenderQualityReport.render_asset_id.in_(asset_ids),
        )
    ).all()
    decisions = db_session.scalars(
        select(db_models.RenderRecoveryDecision).where(
            db_models.RenderRecoveryDecision.render_scene_id.in_(scene_ids),
            db_models.RenderRecoveryDecision.mode == "execute",
        )
    ).all()

    reports_by_asset_type: dict[
        tuple[str, str],
        list[db_models.RenderQualityReport],
    ] = defaultdict(list)
    for report in reports:
        reports_by_asset_type[(report.render_asset_id, report.report_type)].append(report)
    decisions_by_scene: dict[str, list[db_models.RenderRecoveryDecision]] = defaultdict(list)
    for decision in decisions:
        decisions_by_scene[decision.render_scene_id].append(decision)

    evidence: dict[stage_c_recovery_scoring.OutputKey, dict[str, Any]] = {
        key: {
            "scene_status": scene_status_by_key[key],
            "panels": {},
        }
        for key in binding_keys
    }
    for scene_id, key in key_by_scene.items():
        scene_decisions = decisions_by_scene.get(scene_id, [])
        if len(scene_decisions) != 1:
            raise stage_c_recovery_audit.StageCRecoveryAuditError(
                f"每个 scene 必须恰有一条 execute 决策: {key}"
            )
        evidence[key]["decision_action"] = scene_decisions[0].action
        evidence[key]["decision_reason"] = scene_decisions[0].reason_code

    for asset_id, (key, panel_id) in panel_by_asset.items():
        deterministic = _latest_report(
            reports_by_asset_type.get((asset_id, "deterministic"), []),
            key=key,
            report_type="deterministic",
        )
        semantic = _latest_report(
            reports_by_asset_type.get((asset_id, "semantic"), []),
            key=key,
            report_type="semantic",
        )
        unknown_reason = None
        unknown = (semantic.metrics_json or {}).get("unknown_reason")
        if isinstance(unknown, dict) and isinstance(unknown.get("value"), str):
            unknown_reason = unknown["value"]
        evidence[key]["panels"][panel_id] = {
            "deterministic_decision": deterministic.decision,
            "semantic_decision": semantic.decision,
            "semantic_issue_codes": [
                issue["code"]
                for issue in semantic.issues_json or []
                if isinstance(issue, dict)
                and isinstance(issue.get("code"), str)
                and issue["code"]
            ],
            "semantic_unknown_reason": unknown_reason,
        }
    return evidence


def _latest_report(
    reports: list[db_models.RenderQualityReport],
    *,
    key: stage_c_recovery_scoring.OutputKey,
    report_type: str,
) -> db_models.RenderQualityReport:
    if not reports:
        raise stage_c_recovery_audit.StageCRecoveryAuditError(
            f"candidate 缺少 {report_type} report: {key}"
        )
    return max(reports, key=lambda report: (report.created_at, report.id))


def main() -> None:
    parser = argparse.ArgumentParser(description="阶段 C calibration 脱敏逐例失败归因")
    parser.add_argument("--summary", required=True)
    parser.add_argument("--annotations", required=True)
    parser.add_argument("--reveal-map", required=True)
    parser.add_argument("--bindings", required=True)
    parser.add_argument("--manifest", required=True)
    parser.add_argument("--expected-summary-sha256", required=True)
    parser.add_argument("--expected-annotations-sha256", required=True)
    parser.add_argument("--expected-reveal-map-sha256", required=True)
    parser.add_argument("--expected-bindings-sha256", required=True)
    parser.add_argument("--expected-manifest-sha256", required=True)
    parser.add_argument("--out", required=True)
    args = parser.parse_args()

    paths = {
        "summary_sha256": Path(args.summary),
        "annotations_sha256": Path(args.annotations),
        "reveal_map_sha256": Path(args.reveal_map),
        "bindings_sha256": Path(args.bindings),
        "manifest_sha256": Path(args.manifest),
    }
    expected = {
        "summary_sha256": args.expected_summary_sha256,
        "annotations_sha256": args.expected_annotations_sha256,
        "reveal_map_sha256": args.expected_reveal_map_sha256,
        "bindings_sha256": args.expected_bindings_sha256,
        "manifest_sha256": args.expected_manifest_sha256,
    }
    try:
        frozen_hashes = {
            name: _verify_hash(path, expected[name]) for name, path in paths.items()
        }
        summary = _load_json(paths["summary_sha256"])
        if (
            summary.get("schema_version")
            != stage_c_recovery_scoring.SUMMARY_SCHEMA
            or summary.get("calibration_verdict") != "EXTEND"
        ):
            raise stage_c_recovery_audit.StageCRecoveryAuditError(
                "audit 只接受当前冻结的 EXTEND calibration summary"
            )
        annotations = _load_json(paths["annotations_sha256"])
        reveal_map = _load_json(paths["reveal_map_sha256"])
        bindings = _load_json(paths["bindings_sha256"])
        with SessionLocal() as db_session:
            quality_evidence = export_quality_evidence(
                db_session,
                bindings=bindings,
                reveal_map=reveal_map,
            )
        audit = stage_c_recovery_audit.audit_calibration(
            annotations=annotations,
            reveal_map=reveal_map,
            bindings=bindings,
            quality_evidence=quality_evidence,
            frozen_hashes=frozen_hashes,
        )
        target = Path(args.out)
        if target.exists():
            raise stage_c_recovery_audit.StageCRecoveryAuditError(
                f"拒绝覆盖已有 audit: {target}"
            )
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("x", encoding="utf-8") as handle:
            handle.write(json.dumps(audit, ensure_ascii=False, indent=2, sort_keys=True) + "\n")
        print(
            f"[stage-c-audit] outputs={audit['frozen_inputs']['output_count']} "
            f"root_causes={audit['root_cause_counts']} -> {target}"
        )
    except (
        stage_c_recovery_audit.StageCRecoveryAuditError,
        stage_c_recovery_scoring.StageCRecoveryScoringError,
    ) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
