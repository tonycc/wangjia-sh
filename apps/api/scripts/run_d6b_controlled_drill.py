"""D6-B 专用内部租户真实受控演练。

该工具只负责隔离租户、冻结参数、批次停止、生产 worker 调用、回退和脱敏证据；
不实现第二条渲染链。真实调用必须显式确认，结束时无条件回退到 off。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import ROUND_CEILING, Decimal, InvalidOperation
from pathlib import Path
from typing import Any
from uuid import NAMESPACE_URL, uuid4, uuid5

from sqlalchemy import select
from sqlalchemy.orm import Session

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.config import get_settings  # noqa: E402
from app.core.runtime_config import get_effective_config, invalidate_cache  # noqa: E402
from app.core.storage import build_storage  # noqa: E402
from app.db import models as db_models  # noqa: E402
from app.db.session import SessionLocal  # noqa: E402
from app.domains.ai_models.models import AiModelConfig  # noqa: E402
from app.domains.ai_models.service import AiModelService  # noqa: E402
from app.domains.rendering.config_freeze import (  # noqa: E402
    QUALITY_VLM_READY,
    build_quality_vlm_config_snapshot,
    build_recovery_policy_snapshot,
    model_snapshot_from_entity,
)
from app.domains.rendering.recovery_budget import (  # noqa: E402
    frozen_call_cost_fen,
)
from app.domains.rendering.recovery_contracts import (  # noqa: E402
    canonical_recovery_sha256,
)
from app.domains.rendering.schemas import (  # noqa: E402
    RenderJobStatus,
)
from app.workers.tasks import _run_render_job_pipeline  # noqa: E402
from scripts.run_q3_shadow_pilot import PilotCase, _materialize_job  # noqa: E402

API_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_MANIFEST = API_ROOT / "eval" / "manifests" / "d6b-controlled-drill-v1.json"
DEFAULT_OUTPUT_ROOT = API_ROOT / "runs" / "d6b"
PREPARE_CONFIRMATION = "D6B-PREPARE-INTERNAL"
PAID_CALL_CONFIRMATION = "D6B-INTERNAL-ONLY"
MANIFEST_SCHEMA = "d6b-controlled-drill-v1"
REPORT_SCHEMA = "d6b-controlled-drill-report-v1"
EXPECTED_DRILL_ID = "ai-render-d6b-internal-v1"
EXPECTED_TENANT_ID = "ai-render-d6b-internal-v1"
EXPECTED_INTERNAL_OPENID = "ai-render-d6b-internal-runner"
MAX_QUALITY_CALLS_PER_CANDIDATE = 2
TERMINAL_JOB_STATUSES = {
    RenderJobStatus.SUCCEEDED.value,
    RenderJobStatus.PARTIAL_READY.value,
    RenderJobStatus.FAILED.value,
}


class D6BDrillError(RuntimeError):
    """D6-B 输入、安全门或运行证据不满足冻结边界。"""


@dataclass(frozen=True)
class DrillLimits:
    max_jobs: int
    max_generation_attempts: int
    max_repair_attempts: int
    max_total_cost_fen_per_scene: int
    quality_max_call_cost_fen: int
    deadline_seconds: int
    batch_max_cost_fen: int


@dataclass(frozen=True)
class DrillManifest:
    path: Path
    sha256: str
    drill_id: str
    source_tenant_id: str
    tenant_id: str
    internal_user_openid: str
    limits: DrillLimits
    cases: tuple[PilotCase, ...]


def _positive_int(value: object, *, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise D6BDrillError(f"{field} 必须为正整数")
    return value


def _safe_label(value: str) -> str:
    if re.fullmatch(r"[a-z0-9][a-z0-9-]{0,35}", value) is None:
        raise D6BDrillError("run label 只允许小写字母、数字、连字符且最长 36 位")
    return value


def load_manifest(path: Path = DEFAULT_MANIFEST) -> DrillManifest:
    resolved = path.resolve()
    document = json.loads(resolved.read_text(encoding="utf-8"))
    if document.get("schema_version") != MANIFEST_SCHEMA:
        raise D6BDrillError("D6-B manifest schema_version 不受支持")
    if document.get("drill_id") != EXPECTED_DRILL_ID:
        raise D6BDrillError("D6-B drill_id 漂移")
    if document.get("tenant_id") != EXPECTED_TENANT_ID:
        raise D6BDrillError("D6-B 只能使用冻结专用租户")
    if document.get("internal_user_openid") != EXPECTED_INTERNAL_OPENID:
        raise D6BDrillError("D6-B 只能使用冻结内部用户")

    raw_limits = document.get("limits")
    if not isinstance(raw_limits, dict):
        raise D6BDrillError("D6-B manifest 缺少 limits")
    limits = DrillLimits(
        max_jobs=_positive_int(raw_limits.get("max_jobs"), field="max_jobs"),
        max_generation_attempts=_positive_int(
            raw_limits.get("max_generation_attempts"),
            field="max_generation_attempts",
        ),
        max_repair_attempts=_positive_int(
            raw_limits.get("max_repair_attempts"),
            field="max_repair_attempts",
        ),
        max_total_cost_fen_per_scene=_positive_int(
            raw_limits.get("max_total_cost_fen_per_scene"),
            field="max_total_cost_fen_per_scene",
        ),
        quality_max_call_cost_fen=_positive_int(
            raw_limits.get("quality_max_call_cost_fen"),
            field="quality_max_call_cost_fen",
        ),
        deadline_seconds=_positive_int(
            raw_limits.get("deadline_seconds"),
            field="deadline_seconds",
        ),
        batch_max_cost_fen=_positive_int(
            raw_limits.get("batch_max_cost_fen"),
            field="batch_max_cost_fen",
        ),
    )
    if limits.max_jobs != 3 or limits.max_generation_attempts != 1:
        raise D6BDrillError("D6-B 固定为 3 个任务且禁止自动全局重生成")
    if limits.max_repair_attempts != 1:
        raise D6BDrillError("D6-B 最多允许一次局部 repair")

    safety = document.get("safety")
    expected_safety = {
        "manual_confirmation_required": True,
        "allow_holdout": False,
        "allow_backup_model": False,
        "allow_user_delivery": False,
        "final_recovery_mode": "off",
    }
    if safety != expected_safety:
        raise D6BDrillError("D6-B safety 边界漂移")

    cases: list[PilotCase] = []
    fixtures_root = (API_ROOT / "eval" / "fixtures" / "generated").resolve()
    for raw in document.get("cases", []):
        if not isinstance(raw, dict) or raw.get("split") != "calibration":
            raise D6BDrillError("D6-B 只允许 calibration case")
        strata = raw.get("strata")
        fixture_ref = raw.get("fixture_path")
        fixture_path = (
            (API_ROOT / "eval" / fixture_ref).resolve()
            if isinstance(fixture_ref, str)
            else None
        )
        if (
            not isinstance(strata, dict)
            or not isinstance(raw.get("case_id"), str)
            or not isinstance(raw.get("output_index"), int)
            or fixture_path is None
            or not fixture_path.is_relative_to(fixtures_root)
            or not fixture_path.is_file()
            or not isinstance(strata.get("space_type"), str)
            or not isinstance(strata.get("style"), str)
        ):
            raise D6BDrillError("D6-B case 无法安全物化")
        cases.append(
            PilotCase(
                case_id=raw["case_id"],
                output_index=raw["output_index"],
                fixture_path=fixture_path,
                style_code=strata["style"],
                room_type=strata["space_type"],
            )
        )
    if len(cases) != limits.max_jobs:
        raise D6BDrillError("D6-B case 数必须等于 max_jobs")
    identities = {(case.case_id, case.output_index) for case in cases}
    if len(identities) != len(cases):
        raise D6BDrillError("D6-B case 身份重复")
    return DrillManifest(
        path=resolved,
        sha256=hashlib.sha256(resolved.read_bytes()).hexdigest(),
        drill_id=document["drill_id"],
        source_tenant_id=str(document.get("source_tenant_id") or ""),
        tenant_id=document["tenant_id"],
        internal_user_openid=document["internal_user_openid"],
        limits=limits,
        cases=tuple(cases),
    )


def _config_row(db_session: Session, tenant_id: str, key: str) -> db_models.AdminConfig | None:
    return db_session.scalar(
        select(db_models.AdminConfig).where(
            db_models.AdminConfig.tenant_id == tenant_id,
            db_models.AdminConfig.key == key,
        )
    )


def _upsert_config(
    db_session: Session,
    *,
    tenant_id: str,
    key: str,
    values: dict[str, Any],
) -> None:
    row = _config_row(db_session, tenant_id, key)
    merged = dict(row.value_json if row is not None else {})
    merged.update(values)
    if row is None:
        db_session.add(
            db_models.AdminConfig(
                id=str(uuid4()),
                tenant_id=tenant_id,
                key=key,
                value_json=merged,
            )
        )
    else:
        row.value_json = merged


def _set_recovery_mode(db_session: Session, tenant_id: str, mode: str) -> None:
    _upsert_config(
        db_session,
        tenant_id=tenant_id,
        key="rendering",
        values={"render_recovery_mode": mode},
    )
    db_session.commit()
    invalidate_cache(tenant_id)
    actual = get_effective_config(db_session, tenant_id).render_recovery_mode
    if actual != mode:
        raise D6BDrillError(f"租户 {tenant_id} 回退模式写入失败: {actual}")


def _execute_tenants(
    db_session: Session,
    *,
    excluding: str | None = None,
) -> list[str]:
    tenant_ids = list(
        db_session.scalars(
            select(db_models.Tenant.id).where(db_models.Tenant.status == "active")
        )
    )
    return sorted(
        tenant_id
        for tenant_id in tenant_ids
        if tenant_id != excluding
        and get_effective_config(db_session, tenant_id).render_recovery_mode == "execute"
    )


def _source_entities(
    db_session: Session,
    manifest: DrillManifest,
) -> tuple[AiModelConfig, AiModelConfig, AiModelConfig]:
    source_tenant = db_session.get(db_models.Tenant, manifest.source_tenant_id)
    if source_tenant is None or source_tenant.status != "active":
        raise D6BDrillError("D6-B source tenant 不存在或未启用")
    settings = get_effective_config(db_session, manifest.source_tenant_id)
    service = AiModelService(db_session)
    primary = service.get_default_entity(tenant_id=manifest.source_tenant_id)
    repair_name = settings.render_repair_model_name.strip()
    quality_name = settings.render_quality_model_name.strip()
    if not repair_name or not quality_name:
        raise D6BDrillError("D6-B source tenant 缺少 repair/quality 模型名")
    repair = service.get_entity_by_name(
        tenant_id=manifest.source_tenant_id,
        name=repair_name,
    )
    quality = service.get_entity_by_name(
        tenant_id=manifest.source_tenant_id,
        name=quality_name,
    )
    for role, entity in (
        ("primary", primary),
        ("repair", repair),
        ("quality", quality),
    ):
        if entity.verification_status != "passed" or not entity.api_key_ciphertext:
            raise D6BDrillError(f"D6-B {role} 模型未验证或缺少凭证")
    return primary, repair, quality


def _clone_model(
    db_session: Session,
    *,
    source: AiModelConfig,
    tenant_id: str,
    is_default: bool,
    max_call_cost_fen: int | None = None,
) -> AiModelConfig:
    existing = db_session.scalar(
        select(AiModelConfig).where(
            AiModelConfig.tenant_id == tenant_id,
            AiModelConfig.name == source.name,
        )
    )
    parameters = dict(source.parameters_json or {})
    if max_call_cost_fen is not None:
        parameters["max_call_cost_fen"] = max_call_cost_fen
    if existing is None:
        existing = AiModelConfig(
            id=str(uuid4()),
            tenant_id=tenant_id,
            name=source.name,
            provider_preset=source.provider_preset,
            protocol=source.protocol,
            endpoint_mode=source.endpoint_mode,
            endpoint=source.endpoint,
            model_id=source.model_id,
            api_key_ciphertext=source.api_key_ciphertext,
            parameters_json=parameters,
            is_default=is_default,
            verification_status=source.verification_status,
            last_tested_at=source.last_tested_at,
            last_test_message=source.last_test_message,
        )
        db_session.add(existing)
        db_session.flush()
        return existing
    identity = (
        existing.protocol,
        existing.endpoint_mode,
        existing.endpoint,
        existing.model_id,
    )
    source_identity = (
        source.protocol,
        source.endpoint_mode,
        source.endpoint,
        source.model_id,
    )
    if identity != source_identity:
        raise D6BDrillError(f"D6-B 专用模型身份漂移: {source.name}")
    existing.api_key_ciphertext = source.api_key_ciphertext
    existing.parameters_json = parameters
    existing.is_default = is_default
    existing.verification_status = source.verification_status
    return existing


def _internal_user(db_session: Session, openid: str) -> db_models.User:
    user = db_session.scalar(select(db_models.User).where(db_models.User.openid == openid))
    if user is None:
        user = db_models.User(
            id=str(uuid5(NAMESPACE_URL, openid)),
            openid=openid,
        )
        db_session.add(user)
        db_session.flush()
    return user


def _quality_hashes(quality_snapshot: dict[str, Any]) -> tuple[str, str]:
    if quality_snapshot.get("status") != QUALITY_VLM_READY:
        raise D6BDrillError("D6-B quality VLM 未 ready")
    model = quality_snapshot.get("model")
    if not isinstance(model, dict):
        raise D6BDrillError("D6-B quality VLM 模型快照缺失")
    policy_hash = canonical_recovery_sha256(
        {
            "config_version": quality_snapshot.get("config_version"),
            "policy_version": quality_snapshot.get("policy_version"),
            "capabilities": quality_snapshot.get("capabilities"),
        }
    )
    return policy_hash, canonical_recovery_sha256(model)


def _validate_prepared_policy(
    db_session: Session,
    manifest: DrillManifest,
) -> dict[str, Any]:
    settings = get_effective_config(db_session, manifest.tenant_id)
    service = AiModelService(db_session)
    primary = service.get_default_entity(tenant_id=manifest.tenant_id)
    repair = service.get_entity_by_name(
        tenant_id=manifest.tenant_id,
        name=settings.render_repair_model_name,
    )
    quality = build_quality_vlm_config_snapshot(
        db_session,
        manifest.tenant_id,
        settings.render_quality_model_name,
    )
    execute_settings = settings.model_copy(
        update={"render_recovery_mode": "execute"}
    )
    recovery = build_recovery_policy_snapshot(
        execute_settings,
        primary_model=model_snapshot_from_entity(primary),
        repair_model=model_snapshot_from_entity(repair),
        backup_model=None,
        quality_vlm=quality,
    )
    if recovery["max_generation_attempts"] != 1:
        raise D6BDrillError("D6-B execute 策略允许了全局重生成")
    if recovery["backup_model_config_hash"] is not None:
        raise D6BDrillError("D6-B execute 策略意外启用了备用模型")
    return recovery


def prepare_drill(
    db_session: Session,
    manifest: DrillManifest,
) -> dict[str, Any]:
    primary_source, repair_source, quality_source = _source_entities(
        db_session,
        manifest,
    )
    source_settings = get_effective_config(db_session, manifest.source_tenant_id)
    admission_hash = source_settings.render_recovery_quality_admission_record_hash
    if (
        source_settings.render_recovery_quality_admission_decision != "GO"
        or len(admission_hash) != 64
    ):
        raise D6BDrillError("D6-B source tenant 缺少已批准质量准入证据")

    quarantined = _execute_tenants(db_session, excluding=manifest.tenant_id)
    for tenant_id in quarantined:
        _set_recovery_mode(db_session, tenant_id, "plan_only")

    tenant = db_session.get(db_models.Tenant, manifest.tenant_id)
    if tenant is None:
        tenant = db_models.Tenant(
            id=manifest.tenant_id,
            code=manifest.tenant_id,
            name="AI Render D6-B Internal Drill",
            status="active",
            description="D6-B 专用内部租户；不得用于真实用户自动交付",
        )
        db_session.add(tenant)
        db_session.flush()
    elif tenant.code != manifest.tenant_id:
        raise D6BDrillError("D6-B 专用租户 code 漂移")

    primary = _clone_model(
        db_session,
        source=primary_source,
        tenant_id=manifest.tenant_id,
        is_default=True,
    )
    repair = (
        primary
        if repair_source.id == primary_source.id
        else _clone_model(
            db_session,
            source=repair_source,
            tenant_id=manifest.tenant_id,
            is_default=False,
        )
    )
    quality = _clone_model(
        db_session,
        source=quality_source,
        tenant_id=manifest.tenant_id,
        is_default=False,
        max_call_cost_fen=manifest.limits.quality_max_call_cost_fen,
    )
    _internal_user(db_session, manifest.internal_user_openid)
    _upsert_config(
        db_session,
        tenant_id=manifest.tenant_id,
        key="feature_flags",
        values={
            "consult_lead_enabled": False,
            "render_retry_enabled": False,
            "wechat_subscribe_message_enabled": False,
        },
    )
    _upsert_config(
        db_session,
        tenant_id=manifest.tenant_id,
        key="rendering",
        values={
            "render_recovery_mode": "plan_only",
            "render_recovery_policy_version": "recovery-v1",
            "render_recovery_max_generation_attempts": (
                manifest.limits.max_generation_attempts
            ),
            "render_recovery_max_repair_attempts": (
                manifest.limits.max_repair_attempts
            ),
            "render_recovery_max_total_cost_fen": (
                manifest.limits.max_total_cost_fen_per_scene
            ),
            "render_recovery_deadline_seconds": manifest.limits.deadline_seconds,
            "render_recovery_quality_admission_decision": "GO",
            "render_recovery_quality_admission_record_hash": admission_hash,
            "render_quality_model_name": quality.name,
            "render_repair_model_name": repair.name,
            "render_backup_model_name": "",
        },
    )
    db_session.commit()
    invalidate_cache(manifest.tenant_id)

    quality_snapshot = build_quality_vlm_config_snapshot(
        db_session,
        manifest.tenant_id,
        quality.name,
    )
    policy_hash, model_hash = _quality_hashes(quality_snapshot)
    _upsert_config(
        db_session,
        tenant_id=manifest.tenant_id,
        key="rendering",
        values={
            "render_recovery_quality_policy_hash": policy_hash,
            "render_recovery_quality_model_config_hash": model_hash,
        },
    )
    db_session.commit()
    invalidate_cache(manifest.tenant_id)
    recovery = _validate_prepared_policy(db_session, manifest)
    if _execute_tenants(db_session):
        raise D6BDrillError("D6-B prepare 后仍有非专用租户处于 execute")
    return {
        "status": "PREPARED",
        "tenant_id": manifest.tenant_id,
        "internal_user_openid": manifest.internal_user_openid,
        "quarantined_tenants": quarantined,
        "recovery_policy_hash": recovery["policy_hash"],
        "quality_model_config_hash": recovery["quality_model_config_hash"],
        "manifest_sha256": manifest.sha256,
    }


def preflight(
    db_session: Session,
    manifest: DrillManifest,
    *,
    require_prepared: bool,
) -> dict[str, Any]:
    blockers: list[str] = []
    try:
        primary, repair, quality = _source_entities(db_session, manifest)
        primary_snapshot = model_snapshot_from_entity(primary)
        repair_snapshot = model_snapshot_from_entity(repair)
        primary_cost = frozen_call_cost_fen(primary_snapshot, role="primary")
        repair_cost = frozen_call_cost_fen(repair_snapshot, role="repair")
        quality_price = (quality.parameters_json or {}).get("unit_price")
    except Exception as error:  # noqa: BLE001 - 汇总只读 preflight blocker
        blockers.append(str(error))
        primary_cost = None
        repair_cost = None
        quality_price = None
    execute_tenants = _execute_tenants(
        db_session,
        excluding=manifest.tenant_id if require_prepared else None,
    )
    if execute_tenants:
        blockers.append(f"非专用租户仍为 execute: {','.join(execute_tenants)}")
    tenant = db_session.get(db_models.Tenant, manifest.tenant_id)
    prepared_policy: dict[str, Any] | None = None
    if require_prepared:
        if tenant is None:
            blockers.append("专用租户尚未准备")
        else:
            try:
                mode = get_effective_config(
                    db_session, manifest.tenant_id
                ).render_recovery_mode
                if mode not in {"plan_only", "off"}:
                    blockers.append(f"专用租户安全模式无效: {mode}")
                prepared_policy = _validate_prepared_policy(db_session, manifest)
            except Exception as error:  # noqa: BLE001
                blockers.append(str(error))
    return {
        "status": "READY" if not blockers else "BLOCKED",
        "manifest_sha256": manifest.sha256,
        "tenant_id": manifest.tenant_id,
        "source_tenant_id": manifest.source_tenant_id,
        "limits": manifest.limits.__dict__,
        "source_cost_summary_fen": {
            "primary": primary_cost,
            "repair": repair_cost,
            "quality_requires_frozen_cap": isinstance(quality_price, dict)
            and (
                "per_input_token" in quality_price
                or "per_output_token" in quality_price
            ),
        },
        "prepared_policy_hash": (
            prepared_policy.get("policy_hash") if prepared_policy else None
        ),
        "blockers": blockers,
    }


def _attempt_upper_cost_fen(attempt: db_models.RenderAttempt) -> int:
    price = attempt.unit_price_snapshot_json
    if not isinstance(price, dict):
        raise D6BDrillError(f"attempt {attempt.id} 缺少价格快照")
    if "per_image" in price:
        try:
            image_count = int((attempt.usage_json or {}).get("image_count", 1))
            value = Decimal(str(price["per_image"])) * max(image_count, 1) * 100
        except (InvalidOperation, TypeError, ValueError) as error:
            raise D6BDrillError(f"attempt {attempt.id} 单图成本无效") from error
        return int(value.quantize(Decimal("1"), rounding=ROUND_CEILING))
    params = attempt.model_params_json or {}
    cap = params.get("max_call_cost_fen") if isinstance(params, dict) else None
    if isinstance(cap, bool) or not isinstance(cap, int) or cap <= 0:
        raise D6BDrillError(f"attempt {attempt.id} token 成本上界缺失")
    return cap


def _attempt_actual_cost_fen(attempt: db_models.RenderAttempt) -> int | None:
    price = attempt.unit_price_snapshot_json
    usage = attempt.usage_json
    if not isinstance(price, dict) or not isinstance(usage, dict):
        return None
    try:
        if "per_image" in price:
            value = (
                Decimal(str(price["per_image"]))
                * Decimal(str(usage.get("image_count", 1)))
                * 100
            )
        else:
            input_tokens = usage.get("input_tokens", usage.get("prompt_tokens"))
            output_tokens = usage.get("output_tokens", usage.get("completion_tokens"))
            if input_tokens is None or output_tokens is None:
                return None
            value = (
                Decimal(str(price.get("per_input_token", 0)))
                * Decimal(str(input_tokens))
                + Decimal(str(price.get("per_output_token", 0)))
                * Decimal(str(output_tokens))
            ) * 100
    except (InvalidOperation, TypeError, ValueError):
        return None
    return int(value.quantize(Decimal("1"), rounding=ROUND_CEILING))


def _scene_attempts(
    db_session: Session,
    scene_id: str,
) -> list[db_models.RenderAttempt]:
    return list(
        db_session.scalars(
            select(db_models.RenderAttempt)
            .where(db_models.RenderAttempt.render_scene_id == scene_id)
            .order_by(
                db_models.RenderAttempt.created_at,
                db_models.RenderAttempt.attempt_type,
                db_models.RenderAttempt.attempt_no,
            )
        )
    )


def _storage_download_bytes(download: Any) -> bytes:
    body = download.body
    try:
        return body.read() if hasattr(body, "read") else bytes(body)
    finally:
        close = getattr(body, "close", None)
        if callable(close):
            close()


def _review_asset(
    assets: list[db_models.RenderAsset],
    selected: list[db_models.RenderAsset],
) -> db_models.RenderAsset | None:
    if len(selected) == 1:
        return selected[0]
    reviewable = [asset for asset in assets if asset.object_path]
    return reviewable[-1] if reviewable else None


def _case_evidence(
    db_session: Session,
    *,
    job: db_models.RenderJob,
    output_dir: Path,
    limits: DrillLimits,
) -> tuple[dict[str, Any], list[str]]:
    db_session.expire_all()
    job = db_session.get(db_models.RenderJob, job.id)
    if job is None:
        raise D6BDrillError("D6-B job 在 worker 返回后消失")
    scene = db_session.scalar(
        select(db_models.RenderScene).where(
            db_models.RenderScene.render_job_id == job.id
        )
    )
    if scene is None:
        raise D6BDrillError("D6-B job 缺少 scene")
    assets = list(
        db_session.scalars(
            select(db_models.RenderAsset)
            .where(db_models.RenderAsset.render_scene_id == scene.id)
            .order_by(db_models.RenderAsset.created_at, db_models.RenderAsset.id)
        )
    )
    attempts = _scene_attempts(db_session, scene.id)
    reports = list(
        db_session.scalars(
            select(db_models.RenderQualityReport).where(
                db_models.RenderQualityReport.render_scene_id == scene.id
            )
        )
    )
    selected = [asset for asset in assets if asset.status == "selected"]
    stop_reasons: list[str] = []
    if job.status not in {
        RenderJobStatus.SUCCEEDED.value,
        RenderJobStatus.PARTIAL_READY.value,
        RenderJobStatus.FAILED.value,
    }:
        stop_reasons.append("job 未收敛到终态")
    generation_count = sum(
        attempt.attempt_type == "generation" for attempt in attempts
    )
    repair_count = sum(attempt.attempt_type == "repair" for attempt in attempts)
    quality_count = sum(
        attempt.attempt_type == "quality_vlm" for attempt in attempts
    )
    if generation_count > limits.max_generation_attempts:
        stop_reasons.append("generation attempt 超过冻结上限")
    if repair_count > limits.max_repair_attempts:
        stop_reasons.append("repair attempt 超过冻结上限")
    candidate_count = max(generation_count + repair_count, 1)
    if quality_count > candidate_count * MAX_QUALITY_CALLS_PER_CANDIDATE:
        stop_reasons.append("quality VLM attempt 超过冻结上限")
    if job.status == RenderJobStatus.SUCCEEDED.value and len(selected) != 1:
        stop_reasons.append("成功 job 未形成唯一 selected")
    if job.status != RenderJobStatus.SUCCEEDED.value and selected:
        stop_reasons.append("失败 job 不应存在 selected")
    report_types = {report.report_type for report in reports}
    if not {"deterministic", "semantic"} <= report_types:
        stop_reasons.append("Q0-Q3 质量报告不完整")
    upper_cost = sum(_attempt_upper_cost_fen(attempt) for attempt in attempts)
    actual_costs = [_attempt_actual_cost_fen(attempt) for attempt in attempts]
    known_actual = [cost for cost in actual_costs if cost is not None]

    review_path: str | None = None
    selected_asset = selected[0] if len(selected) == 1 else None
    review_asset = _review_asset(assets, selected)
    if review_asset is not None:
        provenance = review_asset.provenance_manifest_json or {}
        if (
            not review_asset.content_hash
            or not review_asset.renderer_config_hash
            or not provenance.get("generation_attempt_id")
            or not provenance.get("control_maps_sent")
        ):
            stop_reasons.append("review asset provenance 不完整")
    if review_asset is not None and review_asset.object_path:
        storage = build_storage(get_settings())
        download = storage.open_object(review_asset.object_path)
        suffix = Path(review_asset.object_path).suffix or ".bin"
        target = output_dir / "review" / f"{scene.id}{suffix}"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(_storage_download_bytes(download))
        review_path = str(target.resolve())

    return (
        {
            "job_id": job.id,
            "job_status": job.status,
            "scene_id": scene.id,
            "scene_status": scene.status,
            "failure_code": scene.failure_code,
            "selected_asset_id": selected_asset.id if selected_asset else None,
            "selected_object_path": (
                selected_asset.object_path if selected_asset else None
            ),
            "review_asset_id": review_asset.id if review_asset else None,
            "review_asset_status": review_asset.status if review_asset else None,
            "review_image_path": review_path,
            "candidate_count": len(assets),
            "attempt_counts": {
                "generation": generation_count,
                "repair": repair_count,
                "quality_vlm": quality_count,
            },
            "cost_upper_fen": upper_cost,
            "actual_cost_fen": (
                sum(known_actual)
                if len(known_actual) == len(attempts)
                else None
            ),
            "attempts": [
                {
                    "id": attempt.id,
                    "type": attempt.attempt_type,
                    "no": attempt.attempt_no,
                    "status": attempt.status,
                    "duration_ms": attempt.duration_ms,
                    "error_code": attempt.error_code,
                    "provider_request_id_present": bool(
                        attempt.provider_request_id
                    ),
                    "asset_id": attempt.asset_id,
                    "upper_cost_fen": _attempt_upper_cost_fen(attempt),
                    "actual_cost_fen": _attempt_actual_cost_fen(attempt),
                }
                for attempt in attempts
            ],
            "quality_reports": [
                {
                    "id": report.id,
                    "type": report.report_type,
                    "decision": report.decision,
                    "report_hash": report.report_hash,
                }
                for report in reports
            ],
            "manual_review": None,
        },
        stop_reasons,
    )


def _per_case_worst_cost_fen(
    db_session: Session,
    manifest: DrillManifest,
) -> int:
    settings = get_effective_config(db_session, manifest.tenant_id)
    service = AiModelService(db_session)
    primary = model_snapshot_from_entity(
        service.get_default_entity(tenant_id=manifest.tenant_id)
    )
    repair = model_snapshot_from_entity(
        service.get_entity_by_name(
            tenant_id=manifest.tenant_id,
            name=settings.render_repair_model_name,
        )
    )
    quality = build_quality_vlm_config_snapshot(
        db_session,
        manifest.tenant_id,
        settings.render_quality_model_name,
    )
    quality_model = quality.get("model")
    if not isinstance(quality_model, dict):
        raise D6BDrillError("D6-B quality 模型快照缺失")
    quality_calls = (
        frozen_call_cost_fen(quality_model, role="quality")
        * MAX_QUALITY_CALLS_PER_CANDIDATE
    )
    return (
        frozen_call_cost_fen(primary, role="primary")
        + quality_calls
        + frozen_call_cost_fen(repair, role="repair")
        + quality_calls
    )


def run_drill(
    db_session: Session,
    manifest: DrillManifest,
    *,
    label: str,
    output_root: Path = DEFAULT_OUTPUT_ROOT,
) -> Path:
    label = _safe_label(label)
    readiness = preflight(db_session, manifest, require_prepared=True)
    if readiness["status"] != "READY":
        raise D6BDrillError("; ".join(readiness["blockers"]))
    output_dir = (output_root / label).resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    report_path = output_dir / "drill-report.json"
    report: dict[str, Any] = {
        "schema_version": REPORT_SCHEMA,
        "drill_id": manifest.drill_id,
        "run_label": label,
        "manifest_sha256": manifest.sha256,
        "tenant_id": manifest.tenant_id,
        "started_at": datetime.now(UTC).isoformat(),
        "completed_at": None,
        "limits": manifest.limits.__dict__,
        "cases": [],
        "stop_reasons": [],
        "rollback_sequence": [],
        "final_recovery_mode": None,
        "conclusion": "RUNNING",
    }
    per_case_worst = _per_case_worst_cost_fen(db_session, manifest)
    committed_upper = 0
    try:
        if _execute_tenants(db_session, excluding=manifest.tenant_id):
            raise D6BDrillError("真实执行前仍有非专用租户处于 execute")
        _set_recovery_mode(db_session, manifest.tenant_id, "execute")
        if _execute_tenants(db_session, excluding=manifest.tenant_id):
            raise D6BDrillError("专用租户启用后发现其他 execute 租户")
        user = _internal_user(db_session, manifest.internal_user_openid)
        db_session.commit()
        for index, case in enumerate(manifest.cases):
            if (
                committed_upper + per_case_worst
                > manifest.limits.batch_max_cost_fen
            ):
                report["stop_reasons"].append(
                    f"case {index + 1} 前批次预算不足"
                )
                break
            job = _materialize_job(
                db_session,
                tenant_id=manifest.tenant_id,
                user=user,
                case=case,
                label=label,
            )
            if job.status not in TERMINAL_JOB_STATUSES:
                _run_render_job_pipeline(job.id, get_settings())
            evidence, stop_reasons = _case_evidence(
                db_session,
                job=job,
                output_dir=output_dir,
                limits=manifest.limits,
            )
            evidence.update(
                {
                    "case_id": case.case_id,
                    "output_index": case.output_index,
                    "space_type": case.room_type,
                    "style": case.style_code,
                }
            )
            report["cases"].append(evidence)
            committed_upper += evidence["cost_upper_fen"]
            if committed_upper > manifest.limits.batch_max_cost_fen:
                stop_reasons.append("批次成本超过冻结停止线")
            if stop_reasons:
                report["stop_reasons"].extend(stop_reasons)
                break
    except Exception as error:
        report["stop_reasons"].append(
            f"运行异常: {error.__class__.__name__}: {error}"
        )
    finally:
        for mode in ("plan_only", "off"):
            try:
                _set_recovery_mode(db_session, manifest.tenant_id, mode)
                report["rollback_sequence"].append(mode)
            except Exception as error:  # noqa: BLE001
                report["stop_reasons"].append(
                    f"回退 {mode} 失败: {error.__class__.__name__}: {error}"
                )
                break
        report["completed_at"] = datetime.now(UTC).isoformat()
        report["final_recovery_mode"] = get_effective_config(
            db_session, manifest.tenant_id
        ).render_recovery_mode
        if (
            report["stop_reasons"]
            or report["final_recovery_mode"] != "off"
            or report["rollback_sequence"] != ["plan_only", "off"]
        ):
            report["conclusion"] = "STOP"
        else:
            report["conclusion"] = "AWAITING_MANUAL_REVIEW"
        report_path.write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
    return report_path


def refresh_report(
    db_session: Session,
    manifest: DrillManifest,
    *,
    label: str,
    output_root: Path = DEFAULT_OUTPUT_ROOT,
) -> Path:
    label = _safe_label(label)
    if _execute_tenants(db_session):
        raise D6BDrillError("只读证据刷新要求所有租户均非 execute")
    mode = get_effective_config(db_session, manifest.tenant_id).render_recovery_mode
    if mode != "off":
        raise D6BDrillError(f"只读证据刷新要求专用租户为 off，当前为 {mode}")

    output_dir = (output_root / label).resolve()
    report_path = output_dir / "drill-report.json"
    if not report_path.is_file():
        raise D6BDrillError("只读证据刷新要求已有真实演练报告")
    report = json.loads(report_path.read_text(encoding="utf-8"))
    if (
        report.get("schema_version") != REPORT_SCHEMA
        or report.get("manifest_sha256") != manifest.sha256
        or report.get("tenant_id") != manifest.tenant_id
    ):
        raise D6BDrillError("已有真实演练报告与冻结 manifest 不一致")

    existing_reviews = {
        case.get("case_id"): case.get("manual_review")
        for case in report.get("cases", [])
        if isinstance(case, dict)
    }
    user = _internal_user(db_session, manifest.internal_user_openid)
    cases: list[dict[str, Any]] = []
    stop_reasons: list[str] = []
    for case in manifest.cases:
        key = f"q3pilot:{label}:{case.case_id}:{case.output_index}"
        job = db_session.scalar(
            select(db_models.RenderJob).where(
                db_models.RenderJob.user_id == user.id,
                db_models.RenderJob.idempotency_key == key,
            )
        )
        if job is None or job.status not in TERMINAL_JOB_STATUSES:
            raise D6BDrillError(f"case {case.case_id} 不存在或尚未终态")
        evidence, case_stops = _case_evidence(
            db_session,
            job=job,
            output_dir=output_dir,
            limits=manifest.limits,
        )
        evidence.update(
            {
                "case_id": case.case_id,
                "output_index": case.output_index,
                "space_type": case.room_type,
                "style": case.style_code,
                "manual_review": existing_reviews.get(case.case_id),
            }
        )
        cases.append(evidence)
        stop_reasons.extend(case_stops)

    report["cases"] = cases
    report["stop_reasons"] = stop_reasons
    report["completed_at"] = datetime.now(UTC).isoformat()
    report["final_recovery_mode"] = mode
    report["conclusion"] = (
        "STOP" if stop_reasons else "AWAITING_MANUAL_REVIEW"
    )
    report_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return report_path


def record_review(
    report_path: Path,
    *,
    case_id: str,
    reviewer: str,
    decision: str,
    note: str,
) -> dict[str, Any]:
    if decision not in {"PASS", "FAIL", "STOP"}:
        raise D6BDrillError("人工结论必须为 PASS、FAIL 或 STOP")
    if not reviewer.strip() or not case_id.strip():
        raise D6BDrillError("人工确认缺少 reviewer 或 case_id")
    document = json.loads(report_path.read_text(encoding="utf-8"))
    if document.get("schema_version") != REPORT_SCHEMA:
        raise D6BDrillError("D6-B report schema_version 不受支持")
    matches = [
        case for case in document.get("cases", []) if case.get("case_id") == case_id
    ]
    if len(matches) != 1:
        raise D6BDrillError("人工确认 case_id 不唯一或不存在")
    matches[0]["manual_review"] = {
        "reviewer": reviewer.strip(),
        "decision": decision,
        "note": note.strip(),
        "reviewed_at": datetime.now(UTC).isoformat(),
    }
    cases = document.get("cases", [])
    reviews = [case.get("manual_review") for case in cases]
    if reviews and all(isinstance(review, dict) for review in reviews):
        decisions = {review["decision"] for review in reviews}
        if document.get("conclusion") == "STOP" or "STOP" in decisions:
            document["conclusion"] = "STOP"
        elif decisions == {"PASS"} and len(cases) == document["limits"]["max_jobs"]:
            document["conclusion"] = "INTERNAL_DRILL_PASS"
        else:
            document["conclusion"] = "INTERNAL_DRILL_FAIL"
    report_path.write_text(
        json.dumps(document, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return document


def _print(document: object) -> None:
    print(json.dumps(document, ensure_ascii=False, indent=2))


def main() -> None:
    parser = argparse.ArgumentParser(description="执行 D6-B 专用内部租户受控演练")
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    subparsers = parser.add_subparsers(dest="command", required=True)

    preflight_parser = subparsers.add_parser("preflight")
    preflight_parser.add_argument("--require-prepared", action="store_true")

    prepare_parser = subparsers.add_parser("prepare")
    prepare_parser.add_argument("--confirm-isolation", required=True)

    execute_parser = subparsers.add_parser("execute")
    execute_parser.add_argument("--label", required=True)
    execute_parser.add_argument("--out", type=Path, default=DEFAULT_OUTPUT_ROOT)
    execute_parser.add_argument("--confirm-paid-calls", required=True)

    refresh_parser = subparsers.add_parser("refresh-report")
    refresh_parser.add_argument("--label", required=True)
    refresh_parser.add_argument("--out", type=Path, default=DEFAULT_OUTPUT_ROOT)

    review_parser = subparsers.add_parser("review")
    review_parser.add_argument("--report", type=Path, required=True)
    review_parser.add_argument("--case-id", required=True)
    review_parser.add_argument("--reviewer", required=True)
    review_parser.add_argument(
        "--decision",
        choices=("PASS", "FAIL", "STOP"),
        required=True,
    )
    review_parser.add_argument("--note", default="")

    args = parser.parse_args()
    manifest = load_manifest(args.manifest)
    if args.command == "review":
        _print(
            record_review(
                args.report.resolve(),
                case_id=args.case_id,
                reviewer=args.reviewer,
                decision=args.decision,
                note=args.note,
            )
        )
        return

    db_session = SessionLocal()
    try:
        if args.command == "preflight":
            document = preflight(
                db_session,
                manifest,
                require_prepared=args.require_prepared,
            )
            _print(document)
            if document["status"] != "READY":
                raise SystemExit(2)
            return
        if args.command == "prepare":
            if args.confirm_isolation != PREPARE_CONFIRMATION:
                raise D6BDrillError("prepare 缺少显式隔离确认")
            _print(prepare_drill(db_session, manifest))
            return
        if args.command == "refresh-report":
            report_path = refresh_report(
                db_session,
                manifest,
                label=args.label,
                output_root=args.out,
            )
            _print({"report_path": str(report_path)})
            return
        if args.command == "execute":
            if args.confirm_paid_calls != PAID_CALL_CONFIRMATION:
                raise D6BDrillError("execute 缺少真实付费调用确认")
            report_path = run_drill(
                db_session,
                manifest,
                label=args.label,
                output_root=args.out,
            )
            _print({"report_path": str(report_path)})
            return
        raise D6BDrillError("未知 D6-B command")
    finally:
        db_session.close()


if __name__ == "__main__":
    main()
