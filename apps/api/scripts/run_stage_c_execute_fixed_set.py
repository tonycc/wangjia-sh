"""执行阶段 C 的 54 输出固定集，并导出隔离的双盲评测材料。

本脚本只接受已经明确批准的真实 execute 配置。它不修改租户 recovery 配置，
以免把评测用开关误留在生产默认配置中。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import secrets
import sys
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.config import get_settings  # noqa: E402
from app.core.storage import build_storage  # noqa: E402
from app.core.tenancy import DEFAULT_TENANT_ID  # noqa: E402
from app.db import models as db_models  # noqa: E402
from app.db.session import SessionLocal  # noqa: E402
from app.domains.rendering.config_freeze import build_renderer_config_snapshot  # noqa: E402
from app.domains.rendering.pipeline import renderer_config_snapshot_hash  # noqa: E402
from scripts.run_q3_shadow_pilot import (  # noqa: E402
    API_ROOT,
    PilotCase,
    Q3PilotRunError,
    _materialize_job,
    _pilot_user,
    _read_fixture_cases,
    _require_real_ready,
    _run_case,
    _slug,
)

DEFAULT_MANIFEST = API_ROOT / "eval" / "manifests" / "stage-c-recovery-execute-v1.json"
DEFAULT_OUTPUT_ROOT = API_ROOT / "runs" / "stage-c"
MANIFEST_SCHEMA_VERSION = "stage-c-recovery-evaluation-v1"
EVAL_SET = "stage-c-recovery-execute-v1"
EXPECTED_CASE_COUNT = 18
EXPECTED_OUTPUT_COUNT = 54
PANEL_LIMIT = 3
EVALUATION_SPLITS = frozenset({"calibration", "holdout"})
CALIBRATION_FREEZE_SCHEMA = "stage-c-recovery-calibration-freeze-v1"
READY_CALIBRATION_SUMMARY_SCHEMA = "stage-c-recovery-calibration-summary-v2"
READY_FOR_HOLDOUT = "READY_FOR_HOLDOUT"
CONFIG_HASH_FIELDS = {
    "quality_admission_record_hash": "quality_admission_record_hash",
    "quality_policy_hash": "quality_policy_hash",
    "quality_model_config_hash": "quality_model_config_hash",
    "primary_model_config_hash": "primary_model_config_hash",
    "repair_model_config_hash": "repair_model_config_hash",
    "backup_model_config_hash": "backup_model_config_hash",
    "recovery_policy_hash": "policy_hash",
}


class StageCFixedSetRunError(Q3PilotRunError):
    """阶段 C 固定集未满足冻结或运行安全条件。"""


@dataclass(frozen=True)
class StageCCase:
    case: PilotCase
    split: str
    strata: dict[str, str]


@dataclass(frozen=True)
class CandidatePanel:
    render_asset_id: str
    status: str
    variant: str
    provider_request_id: str | None
    object_path: str
    image_url: str
    mime_type: str
    image_bytes: bytes


@dataclass(frozen=True)
class FixedSetOutput:
    stage_case: StageCCase
    scene_id: str
    scene_status: str
    candidates: tuple[CandidatePanel, ...]


def _read_stage_c_cases(manifest_path: Path) -> tuple[dict[str, Any], list[StageCCase]]:
    document = json.loads(manifest_path.read_text(encoding="utf-8"))
    if document.get("schema_version") != MANIFEST_SCHEMA_VERSION:
        raise StageCFixedSetRunError("阶段 C manifest schema_version 不受支持")
    if document.get("eval_set") != EVAL_SET:
        raise StageCFixedSetRunError("阶段 C manifest eval_set 不受支持")
    if document.get("independent_generation_outputs_per_case") != 3:
        raise StageCFixedSetRunError("阶段 C manifest 必须固定每 case 3 个基础 generation 输出")
    if document.get("candidate_panel_limit") != PANEL_LIMIT:
        raise StageCFixedSetRunError("阶段 C manifest candidate_panel_limit 必须为 3")
    required_groups = document.get("required_problem_groups")
    if not isinstance(required_groups, list) or len(required_groups) != 11:
        raise StageCFixedSetRunError("阶段 C manifest 必须声明 11 个问题组")
    if len({item for item in required_groups if isinstance(item, str)}) != len(required_groups):
        raise StageCFixedSetRunError("阶段 C manifest 问题组必须是唯一字符串")

    try:
        cases = _read_fixture_cases(
            manifest_path,
            expected_schema_version=MANIFEST_SCHEMA_VERSION,
            expected_output_count=EXPECTED_OUTPUT_COUNT,
            run_name="阶段 C fixed-set",
        )
    except Q3PilotRunError as error:
        raise StageCFixedSetRunError(str(error)) from error
    entries = document.get("cases")
    if not isinstance(entries, list) or len(entries) != EXPECTED_CASE_COUNT:
        raise StageCFixedSetRunError("阶段 C manifest 必须恰好包含 18 个 fixture")
    metadata: dict[str, tuple[str, dict[str, str]]] = {}
    for entry in entries:
        if not isinstance(entry, dict):
            raise StageCFixedSetRunError("阶段 C manifest case 无效")
        case_id = entry.get("case_id")
        split = entry.get("split")
        strata = entry.get("strata")
        if (
            not isinstance(case_id, str)
            or split not in {"calibration", "holdout"}
            or not isinstance(strata, dict)
            or not all(
                isinstance(key, str) and isinstance(value, str) for key, value in strata.items()
            )
        ):
            raise StageCFixedSetRunError(f"阶段 C manifest case 元数据无效: {case_id}")
        if case_id in metadata:
            raise StageCFixedSetRunError(f"阶段 C manifest case 重复: {case_id}")
        metadata[case_id] = (split, dict(strata))
    return document, [
        StageCCase(case=case, split=metadata[case.case_id][0], strata=metadata[case.case_id][1])
        for case in cases
    ]


def _select_split_cases(stage_cases: list[StageCCase], split: str | None) -> list[StageCCase]:
    if split not in EVALUATION_SPLITS:
        raise StageCFixedSetRunError("阶段 C fixed-set 必须显式传入 --split calibration 或 holdout")
    selected = [stage_case for stage_case in stage_cases if stage_case.split == split]
    if not selected:
        raise StageCFixedSetRunError(f"阶段 C manifest 没有 {split} 输出")
    return selected


def _validate_execute_gate(
    *,
    execute: bool,
    mode: str,
    recovery_mode: str | None,
    no_isolate: bool,
    split: str | None,
    manifest_path: Path = DEFAULT_MANIFEST,
    calibration_summary_path: Path | None = None,
    calibration_freeze_path: Path | None = None,
) -> dict[str, Any] | None:
    if not execute:
        raise StageCFixedSetRunError("阶段 C fixed-set 必须显式传入 --execute")
    if mode != "real":
        raise StageCFixedSetRunError("阶段 C fixed-set 只允许 --mode real")
    if recovery_mode != "execute":
        raise StageCFixedSetRunError("阶段 C fixed-set 必须显式传入 --recovery-mode execute")
    if not no_isolate:
        raise StageCFixedSetRunError(
            "阶段 C fixed-set 必须显式传入 --no-isolate，以保持已冻结的模型配置 hash"
        )
    if split not in EVALUATION_SPLITS:
        raise StageCFixedSetRunError(
            "阶段 C fixed-set 必须显式传入 --split calibration 或 holdout"
        )
    if split == "calibration":
        if calibration_summary_path is not None or calibration_freeze_path is not None:
            raise StageCFixedSetRunError("calibration 不接受 holdout freeze 参数")
        return None
    if calibration_summary_path is None or calibration_freeze_path is None:
        raise StageCFixedSetRunError(
            "holdout 必须显式传入 --calibration-summary 和 --calibration-freeze"
        )
    return _validate_holdout_freeze(
        summary_path=calibration_summary_path,
        freeze_path=calibration_freeze_path,
        manifest_path=manifest_path,
    )


def _validate_holdout_freeze(
    *,
    summary_path: Path,
    freeze_path: Path,
    manifest_path: Path,
) -> dict[str, Any]:
    summary = _read_json_object(summary_path, "calibration summary")
    freeze = _read_json_object(freeze_path, "calibration freeze")
    required_freeze_fields = {
        "schema_version",
        "eval_set",
        "calibration_run_label",
        "decision",
        "summary_schema_version",
        "summary_sha256",
        "annotations_sha256",
        "reveal_map_sha256",
        "bindings_sha256",
        "manifest_sha256",
        "renderer_config_snapshot_hash",
        "config_hashes",
        "approved_by",
        "approved_at",
    }
    if set(freeze) != required_freeze_fields:
        raise StageCFixedSetRunError("calibration freeze 字段集合无效")
    if (
        freeze["schema_version"] != CALIBRATION_FREEZE_SCHEMA
        or freeze["eval_set"] != EVAL_SET
        or freeze["decision"] != READY_FOR_HOLDOUT
        or freeze["summary_schema_version"] != READY_CALIBRATION_SUMMARY_SCHEMA
    ):
        raise StageCFixedSetRunError("calibration freeze 版本或 READY_FOR_HOLDOUT 决策无效")
    if (
        summary.get("schema_version") != READY_CALIBRATION_SUMMARY_SCHEMA
        or summary.get("eval_set") != EVAL_SET
        or summary.get("split") != "calibration"
        or summary.get("calibration_verdict") != READY_FOR_HOLDOUT
        or not isinstance(summary.get("run_label"), str)
        or not summary["run_label"]
        or summary.get("run_label") != freeze["calibration_run_label"]
    ):
        raise StageCFixedSetRunError("calibration summary 尚未正式批准进入 holdout")
    for name in (
        "summary_sha256",
        "annotations_sha256",
        "reveal_map_sha256",
        "bindings_sha256",
        "manifest_sha256",
    ):
        _require_sha256(freeze[name], name)
    if _sha256_file(summary_path) != freeze["summary_sha256"]:
        raise StageCFixedSetRunError("calibration summary SHA-256 与 freeze 不一致")
    if _sha256_file(manifest_path) != freeze["manifest_sha256"]:
        raise StageCFixedSetRunError("阶段 C manifest SHA-256 与 calibration freeze 不一致")
    frozen_inputs = summary.get("frozen_inputs")
    if not isinstance(frozen_inputs, dict):
        raise StageCFixedSetRunError("calibration summary 缺少 frozen_inputs")
    for name in (
        "annotations_sha256",
        "reveal_map_sha256",
        "bindings_sha256",
        "manifest_sha256",
    ):
        if frozen_inputs.get(name) != freeze[name]:
            raise StageCFixedSetRunError(f"calibration {name} 与 freeze 不一致")
    approved_by = freeze["approved_by"]
    if (
        not isinstance(approved_by, list)
        or len(approved_by) != 2
        or not all(_valid_approver_alias(alias) for alias in approved_by)
        or len(set(approved_by)) != 2
    ):
        raise StageCFixedSetRunError("holdout freeze 必须由两个不同 alias 批准")
    approved_at = freeze["approved_at"]
    try:
        if not isinstance(approved_at, str):
            raise ValueError
        datetime.strptime(approved_at, "%Y-%m-%dT%H:%M:%SZ")
    except ValueError:
        raise StageCFixedSetRunError(
            "holdout freeze approved_at 必须是 UTC 秒级时间"
        ) from None
    _require_sha256(freeze["renderer_config_snapshot_hash"], "renderer config snapshot")
    config_hashes = freeze["config_hashes"]
    if not isinstance(config_hashes, dict) or set(config_hashes) != set(CONFIG_HASH_FIELDS):
        raise StageCFixedSetRunError("holdout freeze config_hashes 字段集合无效")
    for name, value in config_hashes.items():
        if name == "backup_model_config_hash" and value is None:
            continue
        _require_sha256(value, name)
    return freeze


def _read_json_object(path: Path, label: str) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise StageCFixedSetRunError(f"{label} 无法读取: {path}") from error
    if not isinstance(value, dict):
        raise StageCFixedSetRunError(f"{label} 必须是 JSON object")
    return value


def _sha256_file(path: Path) -> str:
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError as error:
        raise StageCFixedSetRunError(f"冻结文件无法读取: {path}") from error


def _require_sha256(value: object, label: str) -> str:
    if (
        not isinstance(value, str)
        or len(value) != 64
        or any(character not in "0123456789abcdef" for character in value)
    ):
        raise StageCFixedSetRunError(f"{label} SHA-256 无效")
    return value


def _valid_approver_alias(value: object) -> bool:
    return (
        isinstance(value, str)
        and bool(value)
        and value[0].isalnum()
        and all(
            character.isascii() and (character.isalnum() or character in "_-")
            for character in value
        )
    )


def _config_hashes_from_snapshot(snapshot: object) -> dict[str, str | None]:
    recovery = snapshot.get("recovery") if isinstance(snapshot, dict) else None
    if not isinstance(recovery, dict):
        raise StageCFixedSetRunError("源租户冻结快照缺少 recovery")
    hashes = {
        freeze_name: recovery.get(snapshot_name)
        for freeze_name, snapshot_name in CONFIG_HASH_FIELDS.items()
    }
    for name, value in hashes.items():
        if name == "backup_model_config_hash" and value is None:
            continue
        _require_sha256(value, name)
    return hashes


def _validate_runtime_freeze(
    freeze: dict[str, Any] | None,
    snapshot: dict[str, Any],
) -> None:
    if freeze is None:
        return
    actual_snapshot_hash = renderer_config_snapshot_hash(snapshot)
    if actual_snapshot_hash != freeze["renderer_config_snapshot_hash"]:
        raise StageCFixedSetRunError("当前 renderer config snapshot 与 holdout freeze 不一致")
    if _config_hashes_from_snapshot(snapshot) != freeze["config_hashes"]:
        raise StageCFixedSetRunError("当前 recovery 配置 hash 集合与 holdout freeze 不一致")


def _candidate_action(variant: str) -> str:
    if variant == "ai_primary":
        return "PRIMARY"
    if variant == "ai_repaired":
        return "LOCAL_BBOX_REPAIR"
    if variant == "ai_regenerated":
        return "GLOBAL_REGENERATE"
    return "UNKNOWN_VARIANT"


def _read_asset_bytes(storage: Any, asset: db_models.RenderAsset) -> tuple[str, bytes]:
    if not asset.object_path:
        raise StageCFixedSetRunError(f"candidate 缺少 object_path: {asset.id}")
    download = storage.open_object(asset.object_path)
    body = download.body
    try:
        image_bytes = body.read()
    finally:
        close = getattr(body, "close", None)
        if callable(close):
            close()
    mime_type = asset.mime_type or download.content_type
    if (
        not isinstance(image_bytes, bytes)
        or not image_bytes
        or not isinstance(mime_type, str)
        or not mime_type.startswith("image/")
    ):
        raise StageCFixedSetRunError(f"candidate 图片不可用于盲评: {asset.id}")
    return mime_type, image_bytes


def _output_for_scene(
    db_session: Session, *, stage_case: StageCCase, scene: db_models.RenderScene, storage: Any
) -> FixedSetOutput:
    assets = list(db_session.scalars(
        select(db_models.RenderAsset)
        .where(db_models.RenderAsset.render_scene_id == scene.id)
        .order_by(db_models.RenderAsset.created_at.asc(), db_models.RenderAsset.id.asc())
    ))
    if not assets:
        raise StageCFixedSetRunError(f"阶段 C 输出缺少 candidate: {stage_case.case.case_id}")
    if len(assets) > PANEL_LIMIT:
        raise StageCFixedSetRunError(
            f"阶段 C 输出 candidate 超过 {PANEL_LIMIT}: {stage_case.case.case_id}"
        )
    candidates: list[CandidatePanel] = []
    for asset in assets:
        mime_type, image_bytes = _read_asset_bytes(storage, asset)
        candidates.append(
            CandidatePanel(
                render_asset_id=asset.id,
                status=asset.status,
                variant=asset.variant,
                provider_request_id=asset.provider_request_id,
                object_path=asset.object_path or "",
                image_url=asset.image_url,
                mime_type=mime_type,
                image_bytes=image_bytes,
            )
        )
    return FixedSetOutput(
        stage_case=stage_case,
        scene_id=scene.id,
        scene_status=scene.status,
        candidates=tuple(candidates),
    )


def _panel_id(used: set[str], token_factory: Callable[[int], str] = secrets.token_hex) -> str:
    for _ in range(100):
        candidate = f"panel-{token_factory(3)}"
        if candidate not in used:
            used.add(candidate)
            return candidate
    raise StageCFixedSetRunError("无法生成唯一盲评 panel 标识")


def _suffix_for_mime_type(mime_type: str) -> str:
    suffixes = {
        "image/jpeg": ".jpg",
        "image/jpg": ".jpg",
        "image/png": ".png",
        "image/webp": ".webp",
    }
    return suffixes.get(mime_type, ".img")


def _validate_output_dir(output_dir: Path) -> None:
    if output_dir.exists() and any(output_dir.iterdir()):
        raise StageCFixedSetRunError(f"run 输出目录必须为空: {output_dir}")


def _validate_output_records(outputs: list[FixedSetOutput]) -> None:
    output_keys = {
        (output.stage_case.case.case_id, output.stage_case.case.output_index) for output in outputs
    }
    if len(output_keys) != len(outputs):
        raise StageCFixedSetRunError("阶段 C run 输出身份重复")
    for output in outputs:
        panel_count = len(output.candidates)
        if not 1 <= panel_count <= PANEL_LIMIT:
            raise StageCFixedSetRunError(
                f"阶段 C 输出 panel 数必须为 1-{PANEL_LIMIT}: {output.stage_case.case.case_id}"
            )


def _validate_fixed_set_outputs(
    outputs: list[FixedSetOutput], *, expected_output_count: int, split: str
) -> None:
    if len(outputs) != expected_output_count:
        raise StageCFixedSetRunError(
            f"阶段 C {split} run 必须恰好包含 {expected_output_count} 个基础输出，"
            f"实际 {len(outputs)}"
        )
    if any(output.stage_case.split != split for output in outputs):
        raise StageCFixedSetRunError("阶段 C run 不得混合 calibration 与 holdout 输出")
    _validate_output_records(outputs)


def _write_run_package(
    *, output_dir: Path, run_label: str, tenant_id: str, split: str, outputs: list[FixedSetOutput]
) -> tuple[Path, Path, Path]:
    _validate_output_dir(output_dir)
    if split not in EVALUATION_SPLITS:
        raise StageCFixedSetRunError("阶段 C run split 无效")
    if any(output.stage_case.split != split for output in outputs):
        raise StageCFixedSetRunError("阶段 C 盲评包不得混合 calibration 与 holdout 输出")
    _validate_output_records(outputs)
    output_dir.mkdir(parents=True, exist_ok=True)
    panel_dir = output_dir / "blind-panels"
    panel_dir.mkdir()
    used_panel_ids: set[str] = set()
    bindings: list[dict[str, Any]] = []
    blind_records: list[dict[str, Any]] = []
    reveal_records: list[dict[str, Any]] = []
    for output in outputs:
        case = output.stage_case.case
        attempt_alias = f"stage-c-{_slug(run_label)}-{split}-{case.case_id}-{case.output_index}"
        panel_entries: list[dict[str, str]] = []
        reveal_panels: list[dict[str, Any]] = []
        candidate_bindings: list[dict[str, Any]] = []
        for candidate in output.candidates:
            panel_id = _panel_id(used_panel_ids)
            image_file = f"blind-panels/{panel_id}{_suffix_for_mime_type(candidate.mime_type)}"
            (output_dir / image_file).write_bytes(candidate.image_bytes)
            panel_entries.append({"panel_id": panel_id, "image_file": image_file})
            reveal_panels.append({
                "panel_id": panel_id,
                "render_asset_id": candidate.render_asset_id,
                "action": _candidate_action(candidate.variant),
                "variant": candidate.variant,
                "status": candidate.status,
                "provider_request_id": candidate.provider_request_id,
                "object_path": candidate.object_path,
                "image_url": candidate.image_url,
            })
            candidate_bindings.append({
                "render_asset_id": candidate.render_asset_id,
                "status": candidate.status,
                "variant": candidate.variant,
            })
        output_ref = {"attempt_alias": attempt_alias, "output_index": case.output_index}
        bindings.append({
            "case_id": case.case_id,
            "output_ref": output_ref,
            "render_scene_id": output.scene_id,
            "scene_status": output.scene_status,
            "candidates": candidate_bindings,
        })
        blind_records.append({
            "case_id": case.case_id,
            "output_ref": output_ref,
            "split": output.stage_case.split,
            "strata": output.stage_case.strata,
            "panels": panel_entries,
        })
        reveal_records.append(
            {"case_id": case.case_id, "output_ref": output_ref, "panels": reveal_panels}
        )
    bindings_path = output_dir / "bindings.json"
    blind_path = output_dir / "blind-panels.json"
    reveal_path = output_dir / "reveal-map.json"
    bindings_path.write_text(json.dumps({
        "schema_version": "stage-c-recovery-run-bindings-v1",
        "eval_set": EVAL_SET,
        "run_label": run_label,
        "split": split,
        "tenant_id": tenant_id,
        "mode": "real",
        "recovery_mode": "execute",
        "bindings": bindings,
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    blind_path.write_text(json.dumps({
        "schema_version": "stage-c-recovery-blind-panels-v1",
        "eval_set": EVAL_SET,
        "run_label": run_label,
        "split": split,
        "records": blind_records,
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    reveal_path.write_text(json.dumps({
        "schema_version": "stage-c-recovery-reveal-map-v1",
        "eval_set": EVAL_SET,
        "run_label": run_label,
        "split": split,
        "records": reveal_records,
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return bindings_path, blind_path, reveal_path


def run_fixed_set(
    *, manifest_path: Path, output_dir: Path, source_tenant_id: str, label: str,
    execute: bool, mode: str, recovery_mode: str | None, no_isolate: bool, split: str | None,
    calibration_summary_path: Path | None = None,
    calibration_freeze_path: Path | None = None,
) -> tuple[Path, Path, Path]:
    holdout_freeze = _validate_execute_gate(
        execute=execute,
        mode=mode,
        recovery_mode=recovery_mode,
        no_isolate=no_isolate,
        split=split,
        manifest_path=manifest_path,
        calibration_summary_path=calibration_summary_path,
        calibration_freeze_path=calibration_freeze_path,
    )
    _, stage_cases = _read_stage_c_cases(manifest_path)
    split_cases = _select_split_cases(stage_cases, split)
    _validate_output_dir(output_dir)
    if len(stage_cases) != EXPECTED_OUTPUT_COUNT:
        raise StageCFixedSetRunError("阶段 C manifest 未展开为 54 个基础输出")
    db_session = SessionLocal()
    try:
        _require_real_ready(db_session, source_tenant_id)
        snapshot = build_renderer_config_snapshot(db_session, source_tenant_id)
        _validate_runtime_freeze(holdout_freeze, snapshot)
        recovery = snapshot.get("recovery") if isinstance(snapshot, dict) else None
        if not isinstance(recovery, dict) or recovery.get("mode") != "execute":
            raise StageCFixedSetRunError("源租户冻结快照未处于 execute；runner 不会修改该配置")
        storage = build_storage(get_settings())
        user = _pilot_user(db_session)
        outputs: list[FixedSetOutput] = []
        for stage_case in split_cases:
            job = _materialize_job(
                db_session,
                tenant_id=source_tenant_id,
                user=user,
                case=stage_case.case,
                label=label,
            )
            job_recovery = (job.renderer_config_snapshot_json or {}).get("recovery")
            if not isinstance(job_recovery, dict) or job_recovery.get("mode") != "execute":
                raise StageCFixedSetRunError(f"job 未冻结 execute recovery: {job.id}")
            scene, _ = _run_case(
                db_session,
                job=job,
                tenant_id=source_tenant_id,
                mode="real",
                storage=storage,
            )
            outputs.append(
                _output_for_scene(db_session, stage_case=stage_case, scene=scene, storage=storage)
            )
        _validate_fixed_set_outputs(
            outputs, expected_output_count=len(split_cases), split=str(split)
        )
        return _write_run_package(
            output_dir=output_dir,
            run_label=label,
            tenant_id=source_tenant_id,
            split=str(split),
            outputs=outputs,
        )
    finally:
        db_session.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="执行阶段 C 54 输出 execute fixed-set")
    parser.add_argument("--label", required=True, help="本次固定集 run 标签")
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument("--tenant-id", default=DEFAULT_TENANT_ID)
    parser.add_argument("--out", type=Path, default=None)
    parser.add_argument("--split", choices=("calibration", "holdout"), required=True)
    parser.add_argument("--execute", action="store_true", help="确认实际执行供应商调用")
    parser.add_argument("--mode", choices=("fake", "real"), default="fake")
    parser.add_argument("--recovery-mode", choices=("off", "plan_only", "execute"), default=None)
    parser.add_argument("--no-isolate", action="store_true", help="确认使用已冻结 hash 的评测租户")
    parser.add_argument("--calibration-summary", type=Path)
    parser.add_argument("--calibration-freeze", type=Path)
    args = parser.parse_args()
    try:
        _validate_execute_gate(
            execute=args.execute,
            mode=args.mode,
            recovery_mode=args.recovery_mode,
            no_isolate=args.no_isolate,
            split=args.split,
            manifest_path=args.manifest,
            calibration_summary_path=args.calibration_summary,
            calibration_freeze_path=args.calibration_freeze,
        )
        output_dir = args.out or DEFAULT_OUTPUT_ROOT / _slug(args.label) / args.split
        bindings, blind_panels, reveal_map = run_fixed_set(
            manifest_path=args.manifest,
            output_dir=output_dir,
            source_tenant_id=args.tenant_id,
            label=args.label,
            execute=args.execute,
            mode=args.mode,
            recovery_mode=args.recovery_mode,
            no_isolate=args.no_isolate,
            split=args.split,
            calibration_summary_path=args.calibration_summary,
            calibration_freeze_path=args.calibration_freeze,
        )
    except Q3PilotRunError as error:
        parser.error(str(error))
    print(f"[stage-c-fixed-set] bindings: {bindings}")
    print(f"[stage-c-fixed-set] blind panels: {blind_panels}")
    print(f"[stage-c-fixed-set] reveal map (restricted): {reveal_map}")


if __name__ == "__main__":
    main()
