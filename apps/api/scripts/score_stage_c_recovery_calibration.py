"""对已定稿的阶段 C calibration 双盲结果执行正式揭盲评分。

不传 admission profile 时只生成历史 summary-v1/EXTEND；显式冻结 profile 及其 hash
后才允许生成 summary-v2 准入裁决。
"""

from __future__ import annotations

import argparse
import hashlib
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
from scripts import stage_c_recovery_scoring  # noqa: E402

DEFAULT_MANIFEST = "eval/manifests/stage-c-recovery-execute-v1.json"


def _load_json(path: Path) -> dict[str, Any]:
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise stage_c_recovery_scoring.StageCRecoveryScoringError(
            f"无法读取 JSON: {path}"
        ) from error
    if not isinstance(document, dict):
        raise stage_c_recovery_scoring.StageCRecoveryScoringError(
            f"JSON 顶层必须是对象: {path}"
        )
    return document


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    try:
        with path.open("rb") as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(chunk)
    except OSError as error:
        raise stage_c_recovery_scoring.StageCRecoveryScoringError(
            f"无法计算 SHA-256: {path}"
        ) from error
    return digest.hexdigest()


def _verify_hash(path: Path, expected: str) -> str:
    actual = _sha256(path)
    if actual != expected:
        raise stage_c_recovery_scoring.StageCRecoveryScoringError(
            f"冻结输入 SHA-256 漂移: {path}; expected={expected}, actual={actual}"
        )
    return actual


def export_db_evidence(
    db_session: Session,
    *,
    bindings: dict[str, Any],
    reveal_map: dict[str, Any],
) -> tuple[list[dict[str, Any]], dict[stage_c_recovery_scoring.OutputKey, dict[str, Any]]]:
    binding_records = bindings.get("bindings")
    reveal_records = reveal_map.get("records")
    if not isinstance(binding_records, list) or not isinstance(reveal_records, list):
        raise stage_c_recovery_scoring.StageCRecoveryScoringError(
            "bindings/reveal records 无效"
        )
    binding_keys = [stage_c_recovery_scoring.output_key(record) for record in binding_records]
    reveal_keys = [stage_c_recovery_scoring.output_key(record) for record in reveal_records]
    if binding_keys != reveal_keys:
        raise stage_c_recovery_scoring.StageCRecoveryScoringError(
            "bindings/reveal 输出身份或顺序不一致"
        )

    key_by_scene: dict[str, stage_c_recovery_scoring.OutputKey] = {}
    actions_by_scene: dict[str, list[str]] = {}
    reveal_asset_action: dict[str, str] = {}
    reveal_asset_fact: dict[str, tuple[str, str]] = {}
    for key, binding, reveal in zip(binding_keys, binding_records, reveal_records, strict=True):
        scene_id = binding.get("render_scene_id")
        if not isinstance(scene_id, str) or not scene_id or scene_id in key_by_scene:
            raise stage_c_recovery_scoring.StageCRecoveryScoringError(
                f"binding scene 身份无效或重复: {key}"
            )
        key_by_scene[scene_id] = key
        panels = reveal.get("panels")
        if not isinstance(panels, list) or not panels:
            raise stage_c_recovery_scoring.StageCRecoveryScoringError(
                f"reveal panels 为空: {key}"
            )
        actions = [panel.get("action") for panel in panels]
        if actions.count("PRIMARY") != 1:
            raise stage_c_recovery_scoring.StageCRecoveryScoringError(
                f"reveal 必须恰有一个 PRIMARY: {key}"
            )
        actions_by_scene[scene_id] = [
            "PRIMARY",
            *[action for action in actions if action != "PRIMARY"],
        ]
        for panel in panels:
            asset_id = panel.get("render_asset_id")
            action = panel.get("action")
            status = panel.get("status")
            variant = panel.get("variant")
            if (
                not isinstance(asset_id, str)
                or not asset_id
                or asset_id in reveal_asset_action
                or action not in stage_c_recovery_scoring.ALLOWED_ACTIONS
                or status not in {"candidate", "selected", "rejected"}
                or not isinstance(variant, str)
            ):
                raise stage_c_recovery_scoring.StageCRecoveryScoringError(
                    f"reveal candidate 身份无效或重复: {key}"
                )
            reveal_asset_action[asset_id] = action
            reveal_asset_fact[asset_id] = status, variant

    scene_ids = list(key_by_scene)
    asset_ids = list(reveal_asset_action)
    scenes = db_session.scalars(
        select(db_models.RenderScene).where(db_models.RenderScene.id.in_(scene_ids))
    ).all()
    assets = db_session.scalars(
        select(db_models.RenderAsset).where(db_models.RenderAsset.id.in_(asset_ids))
    ).all()
    attempts = db_session.scalars(
        select(db_models.RenderAttempt).where(
            db_models.RenderAttempt.render_scene_id.in_(scene_ids)
        )
    ).all()
    reports = db_session.scalars(
        select(db_models.RenderQualityReport).where(
            db_models.RenderQualityReport.render_scene_id.in_(scene_ids)
        )
    ).all()
    decisions = db_session.scalars(
        select(db_models.RenderRecoveryDecision).where(
            db_models.RenderRecoveryDecision.render_scene_id.in_(scene_ids),
            db_models.RenderRecoveryDecision.mode == "execute",
        )
    ).all()
    scene_by_id = _unique_by_id(scenes, scene_ids, "scene")
    asset_by_id = _unique_by_id(assets, asset_ids, "asset")
    attempt_by_id = {attempt.id: attempt for attempt in attempts}

    reports_by_asset: dict[str, list[db_models.RenderQualityReport]] = defaultdict(list)
    quality_action_by_attempt: dict[str, str] = {}
    quality_action_by_input: dict[tuple[str, str], set[str]] = defaultdict(set)
    for report in reports:
        reports_by_asset[report.render_asset_id].append(report)
        action = reveal_asset_action.get(report.render_asset_id)
        if report.source_attempt_id and action:
            quality_action_by_attempt[report.source_attempt_id] = action
            source_attempt = attempt_by_id.get(report.source_attempt_id)
            if source_attempt is not None and source_attempt.input_hash:
                quality_action_by_input[
                    (source_attempt.render_scene_id, source_attempt.input_hash)
                ].add(action)

    decisions_by_scene: dict[str, list[db_models.RenderRecoveryDecision]] = defaultdict(list)
    for decision in decisions:
        decisions_by_scene[decision.render_scene_id].append(decision)

    attempts_by_scene: dict[str, list[db_models.RenderAttempt]] = defaultdict(list)
    for attempt in attempts:
        attempts_by_scene[attempt.render_scene_id].append(attempt)

    attempt_evidence: list[dict[str, Any]] = []
    provenance: dict[stage_c_recovery_scoring.OutputKey, dict[str, Any]] = {}
    for scene_id, key in key_by_scene.items():
        scene = scene_by_id[scene_id]
        if len(decisions_by_scene.get(scene_id, [])) != 1:
            raise stage_c_recovery_scoring.StageCRecoveryScoringError(
                f"每个 scene 必须恰有一条 execute 恢复决策: {key}"
            )
        scene_attempts = attempts_by_scene.get(scene_id, [])
        generation_attempts = sorted(
            (
                attempt
                for attempt in scene_attempts
                if attempt.attempt_type == "generation"
            ),
            key=lambda attempt: attempt.attempt_no,
        )
        expected_actions = actions_by_scene[scene_id]
        if len(generation_attempts) != len(expected_actions):
            raise stage_c_recovery_scoring.StageCRecoveryScoringError(
                f"generation attempt 与 reveal candidate 数量不一致: {key}"
            )
        generation_actions = {
            attempt.id: action
            for attempt, action in zip(generation_attempts, expected_actions, strict=True)
        }
        for attempt in sorted(scene_attempts, key=lambda row: (row.attempt_type, row.attempt_no)):
            if attempt.attempt_type == "generation":
                action = generation_actions[attempt.id]
            elif attempt.attempt_type == "quality_vlm":
                action = quality_action_by_attempt.get(attempt.id)
                if action is None and attempt.input_hash:
                    candidates = quality_action_by_input.get(
                        (scene_id, attempt.input_hash),
                        set(),
                    )
                    if len(candidates) == 1:
                        action = next(iter(candidates))
                if action is None:
                    raise stage_c_recovery_scoring.StageCRecoveryScoringError(
                        f"quality_vlm attempt 无法对应 reveal action: {key}"
                    )
            else:
                raise stage_c_recovery_scoring.StageCRecoveryScoringError(
                    f"未知 attempt_type={attempt.attempt_type!r}: {key}"
                )
            if not isinstance(attempt.input_hash, str) or not attempt.input_hash:
                raise stage_c_recovery_scoring.StageCRecoveryScoringError(
                    f"attempt 缺少 input_hash: {key}"
                )
            attempt_evidence.append(
                {
                    "key": key,
                    "attempt_type": attempt.attempt_type,
                    "action": action,
                    "attempt_no": attempt.attempt_no,
                    "status": attempt.status,
                    "duration_ms": attempt.duration_ms,
                    "usage_json": attempt.usage_json,
                    "unit_price_snapshot_json": attempt.unit_price_snapshot_json,
                    "input_hash": attempt.input_hash,
                    "provider_receipt": bool(attempt.provider_request_id),
                    "error_code": attempt.error_code,
                }
            )

        selected_assets = [
            asset_id
            for asset_id, (status, _) in reveal_asset_fact.items()
            if status == "selected" and asset_by_id[asset_id].render_scene_id == scene_id
        ]
        if scene.status == "SUCCEEDED" and len(selected_assets) != 1:
            raise stage_c_recovery_scoring.StageCRecoveryScoringError(
                f"成功 scene 的 selected candidate 无效: {key}"
            )
        if scene.status == "FAILED" and selected_assets:
            raise stage_c_recovery_scoring.StageCRecoveryScoringError(
                f"失败 scene 不得有 selected candidate: {key}"
            )
        selected_asset_id = selected_assets[0] if selected_assets else None
        if scene.selected_asset_id != selected_asset_id:
            raise stage_c_recovery_scoring.StageCRecoveryScoringError(
                f"scene.selected_asset_id 与 reveal 漂移: {key}"
            )
        for asset_id in [
            asset_id
            for asset_id, asset in asset_by_id.items()
            if asset.render_scene_id == scene_id
        ]:
            asset = asset_by_id[asset_id]
            if (asset.status, asset.variant) != reveal_asset_fact[asset_id]:
                raise stage_c_recovery_scoring.StageCRecoveryScoringError(
                    f"DB asset 与 reveal status/variant 漂移: {key}"
                )

        if selected_asset_id is None:
            provenance[key] = {
                "selected": False,
                "complete": True,
                "missing_categories": [],
            }
            continue
        selected = asset_by_id[selected_asset_id]
        selected_provenance = selected.provenance_manifest_json or {}
        selected_reports = reports_by_asset.get(selected_asset_id, [])
        report_types = {report.report_type for report in selected_reports}
        missing = []
        required_values = {
            "asset_content_hash": selected.content_hash,
            "asset_object_path": selected.object_path,
            "asset_input_hash": selected.render_input_hash,
            "asset_renderer_config_hash": selected.renderer_config_hash,
            "generation_attempt": selected_provenance.get("generation_attempt_id"),
            "quality_report_links": selected_provenance.get("quality_reports"),
            "deterministic_report": "deterministic" if "deterministic" in report_types else None,
            "semantic_report": "semantic" if "semantic" in report_types else None,
            "recovery_decision": decisions_by_scene[scene_id][0].id,
        }
        for category, value in required_values.items():
            if value is None or value == "" or value == () or value == []:
                missing.append(category)
        generation_attempt_id = selected_provenance.get("generation_attempt_id")
        if generation_attempt_id not in attempt_by_id:
            if "generation_attempt" not in missing:
                missing.append("generation_attempt")
        provenance[key] = {
            "selected": True,
            "complete": not missing,
            "missing_categories": sorted(set(missing)),
        }
    return attempt_evidence, provenance


def _unique_by_id(rows: list[Any], expected_ids: list[str], kind: str) -> dict[str, Any]:
    by_id = {row.id: row for row in rows}
    if len(by_id) != len(rows) or set(by_id) != set(expected_ids):
        raise stage_c_recovery_scoring.StageCRecoveryScoringError(
            f"DB {kind} 身份集合不一致"
        )
    return by_id


def main() -> None:
    parser = argparse.ArgumentParser(description="阶段 C calibration 正式揭盲评分")
    parser.add_argument("--annotations", required=True)
    parser.add_argument("--reveal-map", required=True)
    parser.add_argument("--bindings", required=True)
    parser.add_argument("--manifest", default=DEFAULT_MANIFEST)
    parser.add_argument("--expected-annotations-sha256", required=True)
    parser.add_argument("--expected-reveal-map-sha256", required=True)
    parser.add_argument("--expected-bindings-sha256", required=True)
    parser.add_argument("--expected-manifest-sha256", required=True)
    parser.add_argument("--admission-profile")
    parser.add_argument("--expected-admission-profile-sha256")
    parser.add_argument("--out", required=True)
    args = parser.parse_args()
    if bool(args.admission_profile) != bool(args.expected_admission_profile_sha256):
        parser.error(
            "--admission-profile 与 --expected-admission-profile-sha256 必须同时传入"
        )

    paths = {
        "annotations_sha256": Path(args.annotations),
        "reveal_map_sha256": Path(args.reveal_map),
        "bindings_sha256": Path(args.bindings),
        "manifest_sha256": Path(args.manifest),
    }
    expected = {
        "annotations_sha256": args.expected_annotations_sha256,
        "reveal_map_sha256": args.expected_reveal_map_sha256,
        "bindings_sha256": args.expected_bindings_sha256,
        "manifest_sha256": args.expected_manifest_sha256,
    }
    try:
        frozen_hashes = {
            name: _verify_hash(path, expected[name]) for name, path in paths.items()
        }
        annotations = _load_json(paths["annotations_sha256"])
        reveal_map = _load_json(paths["reveal_map_sha256"])
        bindings = _load_json(paths["bindings_sha256"])
        manifest = _load_json(paths["manifest_sha256"])
        required_groups = manifest.get("required_problem_groups")
        if not isinstance(required_groups, list):
            raise stage_c_recovery_scoring.StageCRecoveryScoringError(
                "manifest 缺少 required_problem_groups"
            )
        with SessionLocal() as db_session:
            attempts, provenance = export_db_evidence(
                db_session,
                bindings=bindings,
                reveal_map=reveal_map,
            )
        summary = stage_c_recovery_scoring.score_calibration(
            annotations=annotations,
            reveal_map=reveal_map,
            bindings=bindings,
            required_problem_groups=required_groups,
            attempts=attempts,
            provenance=provenance,
            frozen_hashes=frozen_hashes,
        )
        if args.admission_profile:
            profile_path = Path(args.admission_profile)
            profile_sha256 = _verify_hash(
                profile_path,
                args.expected_admission_profile_sha256,
            )
            summary = stage_c_recovery_scoring.apply_controlled_admission_profile(
                summary,
                admission_profile=_load_json(profile_path),
                admission_profile_sha256=profile_sha256,
            )
        target = Path(args.out)
        if target.exists():
            raise stage_c_recovery_scoring.StageCRecoveryScoringError(
                f"拒绝覆盖已有 summary: {target}"
            )
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("x", encoding="utf-8") as handle:
            handle.write(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True) + "\n")
        print(
            f"[stage-c-scoring] outputs={summary['frozen_inputs']['output_count']} "
            f"panels={summary['frozen_inputs']['panel_count']} "
            f"verdict={summary['calibration_verdict']} -> {target}"
        )
    except stage_c_recovery_scoring.StageCRecoveryScoringError as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
