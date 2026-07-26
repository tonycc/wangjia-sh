"""从内部质量表导出脱敏 Q3 shadow pilot 输入。

bindings 文件仅在 git-ignore 的 runs 目录保存资产 ID；本脚本输出的 JSONL 只保留
case/output alias、严格 Q3 report 和 attempt 运行指标，供 score_q3_shadow_pilot.py 使用。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from sqlalchemy import select

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.tenancy import DEFAULT_TENANT_ID  # noqa: E402
from app.db import models as db_models  # noqa: E402
from app.db.session import SessionLocal  # noqa: E402
from app.domains.rendering.semantic_quality import (  # noqa: E402
    SEMANTIC_QUALITY_REPORT_SCHEMA_VERSION,
    parse_semantic_quality_report,
)

_METRIC_FIELDS = {
    "room_type_match": "bool",
    "visible_opening_recall": "ratio",
    "unexpected_opening_count": "count",
    "opening_position_match": "bool",
    "core_furniture_recall": "ratio",
    "furniture_position_match": "bool",
    "camera_composition_match": "bool",
    "wireframe_or_placeholder_detected": "bool",
    "severe_structure_drift": "bool",
    "aesthetic_score": "ratio",
    "confidence": "ratio",
}
_UNKNOWN_REASONS_WITHOUT_VALID_JSON = {"response_invalid", "provider_unavailable"}


class Q3PilotExportError(ValueError):
    """内部绑定、质量报告或 attempt 无法安全导出为 pilot 输入。"""


def _metric_value(row: object, name: str) -> object:
    metrics = getattr(row, "metrics_json", None)
    entry = metrics.get(name) if isinstance(metrics, dict) else None
    if not isinstance(entry, dict) or "value" not in entry:
        raise Q3PilotExportError(f"Q3 semantic report 缺少 metric: {name}")
    return entry["value"]


def semantic_report_payload(row: object) -> dict[str, Any]:
    """从 immutable semantic report 行无损重建并严格校验 provider report。"""
    if getattr(row, "schema_version", None) != SEMANTIC_QUALITY_REPORT_SCHEMA_VERSION:
        raise Q3PilotExportError("Q3 semantic report schema_version 不受支持")
    decision = getattr(row, "decision", None)
    if decision not in {"PASS", "FAIL", "UNKNOWN"}:
        raise Q3PilotExportError("Q3 semantic report decision 无效")
    payload: dict[str, Any] = {"schema_version": SEMANTIC_QUALITY_REPORT_SCHEMA_VERSION}
    for name, kind in _METRIC_FIELDS.items():
        value = _metric_value(row, name)
        if kind == "bool":
            is_binary_number = (
                not isinstance(value, bool)
                and isinstance(value, (int, float))
                and value in {0, 1}
            )
            if not isinstance(value, bool) and not is_binary_number:
                raise Q3PilotExportError(f"Q3 semantic report bool metric 无效: {name}")
            payload[name] = bool(value)
        elif kind == "count":
            if (
                isinstance(value, bool)
                or not isinstance(value, (int, float))
                or int(value) != value
            ):
                raise Q3PilotExportError(f"Q3 semantic report count metric 无效: {name}")
            payload[name] = int(value)
        else:
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise Q3PilotExportError(f"Q3 semantic report ratio metric 无效: {name}")
            payload[name] = float(value)
    issues: list[dict[str, Any]] = []
    for issue in getattr(row, "issues_json", []) or []:
        if not isinstance(issue, dict):
            raise Q3PilotExportError("Q3 semantic report issue 无效")
        evidence = issue.get("evidence")
        refs = evidence.get("refs") if isinstance(evidence, dict) else []
        item: dict[str, Any] = {
            "code": issue.get("code"),
            "severity": issue.get("severity"),
            "confidence": issue.get("confidence"),
        }
        if issue.get("object_id") is not None:
            item["expected_id"] = issue["object_id"]
        if issue.get("bbox") is not None:
            item["observed_bbox"] = issue["bbox"]
        if refs:
            item["evidence_refs"] = refs
        issues.append(item)
    unknown_reason = _metric_value(row, "unknown_reason") if decision == "UNKNOWN" else None
    if decision == "UNKNOWN" and not isinstance(unknown_reason, str):
        raise Q3PilotExportError("Q3 UNKNOWN report 缺少持久化 unknown_reason")
    payload.update({"issues": issues, "decision": decision, "unknown_reason": unknown_reason})
    try:
        parse_semantic_quality_report(payload)
    except ValueError as error:
        raise Q3PilotExportError(f"Q3 semantic report 无法重建 strict payload: {error}") from error
    return payload


def _load_manifest(path: str) -> tuple[dict[tuple[str, int], str], set[tuple[str, int]]]:
    manifest = json.loads(Path(path).read_text(encoding="utf-8"))
    if manifest.get("schema_version") != "eval-manifest-v1":
        raise Q3PilotExportError("pilot manifest schema_version 不受支持")
    splits: dict[tuple[str, int], str] = {}
    for case in manifest.get("cases", []):
        if not isinstance(case, dict):
            raise Q3PilotExportError("pilot manifest case 无效")
        case_id, split, count = case.get("case_id"), case.get("split"), case.get("outputs_per_case")
        if not isinstance(case_id, str) or split not in {"calibration", "holdout"}:
            raise Q3PilotExportError("pilot manifest case 身份或 split 无效")
        if not isinstance(count, int) or count < 1:
            raise Q3PilotExportError("pilot manifest outputs_per_case 无效")
        for output_index in range(count):
            key = (case_id, output_index)
            if key in splits:
                raise Q3PilotExportError(f"pilot manifest 输出重复: {key}")
            splits[key] = split
    if not splits:
        raise Q3PilotExportError("pilot manifest 为空")
    return splits, set(splits)


def _load_bindings(path: str) -> list[dict[str, Any]]:
    document = json.loads(Path(path).read_text(encoding="utf-8"))
    bindings = document.get("bindings") if isinstance(document, dict) else None
    if not isinstance(bindings, list):
        raise Q3PilotExportError("bindings 必须是含 bindings array 的 JSON object")
    return bindings


def export_pilot_inputs(
    db_session: Any,
    *,
    tenant_id: str,
    manifest_path: str,
    bindings_path: str,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """读取内部 ID 绑定，返回不含内部 ID 的 predictions / attempts JSONL 行。"""
    split_by_key, expected = _load_manifest(manifest_path)
    predictions: list[dict[str, Any]] = []
    attempts: list[dict[str, Any]] = []
    seen: set[tuple[str, int]] = set()
    for binding in _load_bindings(bindings_path):
        if not isinstance(binding, dict):
            raise Q3PilotExportError("binding 必须是 object")
        try:
            key = (str(binding["case_id"]), int(binding["output_index"]))
            asset_id = str(binding["render_asset_id"])
            attempt_alias = str(binding["attempt_alias"])
        except (KeyError, TypeError, ValueError) as error:
            raise Q3PilotExportError("binding 缺少 case/output/asset/alias") from error
        if key in seen:
            raise Q3PilotExportError(f"binding 输出重复: {key}")
        seen.add(key)
        reports = db_session.scalars(
            select(db_models.RenderQualityReport).where(
                db_models.RenderQualityReport.tenant_id == tenant_id,
                db_models.RenderQualityReport.render_asset_id == asset_id,
                db_models.RenderQualityReport.report_type == "semantic",
            ).order_by(
                db_models.RenderQualityReport.created_at.desc(),
                db_models.RenderQualityReport.id.desc(),
            )
        ).all()
        if not reports:
            raise Q3PilotExportError(f"binding 缺少 semantic report: {key}")
        # 质量报告 insert-only。修复请求表达/能力上限后会得到新的 input hash，
        # 同一资产保留历史报告是正常审计行为；pilot 只导出最新可追溯事实。
        report = reports[0]
        attempt = db_session.get(db_models.RenderAttempt, report.source_attempt_id)
        if attempt is None or attempt.attempt_type != "quality_vlm":
            raise Q3PilotExportError(f"semantic report 未关联 quality_vlm attempt: {key}")
        payload = semantic_report_payload(report)
        output_ref = {"attempt_alias": attempt_alias, "output_index": key[1]}
        predictions.append({"case_id": key[0], "output_ref": output_ref, "report": payload})
        attempts.append(
            {
                "case_id": key[0],
                "output_ref": output_ref,
                "split": split_by_key.get(key),
                "attempt_type": attempt.attempt_type,
                "status": attempt.status,
                "duration_ms": attempt.duration_ms,
                "usage_json": attempt.usage_json,
                "unit_price_snapshot_json": attempt.unit_price_snapshot_json,
                "json_valid": payload["unknown_reason"]
                not in _UNKNOWN_REASONS_WITHOUT_VALID_JSON,
            }
        )
    if seen != expected:
        raise Q3PilotExportError(
            f"bindings 与 manifest 输出不一致: missing={sorted(expected - seen)}, "
            f"extra={sorted(seen - expected)}"
        )
    return predictions, attempts


def _write_jsonl(path: str, rows: list[dict[str, Any]]) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        "".join(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n" for row in rows),
        encoding="utf-8",
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="导出脱敏 Q3 shadow pilot JSONL")
    parser.add_argument("--bindings", required=True, help="git-ignore 的内部资产绑定 JSON")
    parser.add_argument("--predictions-out", required=True)
    parser.add_argument("--attempts-out", required=True)
    parser.add_argument("--manifest", default="eval/manifests/q3-pilot-30-v1.json")
    parser.add_argument("--tenant-id", default=DEFAULT_TENANT_ID)
    args = parser.parse_args()
    db_session = SessionLocal()
    try:
        predictions, attempts = export_pilot_inputs(
            db_session,
            tenant_id=args.tenant_id,
            manifest_path=args.manifest,
            bindings_path=args.bindings,
        )
    finally:
        db_session.close()
    _write_jsonl(args.predictions_out, predictions)
    _write_jsonl(args.attempts_out, attempts)
    print(f"[q3-shadow-pilot-export] {len(predictions)} outputs exported")


if __name__ == "__main__":
    main()
