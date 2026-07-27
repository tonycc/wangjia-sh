"""本地隔离执行固定 Q3 shadow pilot。

该工具把脱敏 fixture 物化成正式冻结 SceneSpec，再复用 ``RenderPipeline`` 与
``run_quality_evaluation``。fake 模式仅用于端到端协议验证；real 模式会调用已冻结
的主渲染模型与 Q3 VLM，必须显式 ``--execute``，并拒绝未确认的零成本快照。
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import re
import sys
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import NAMESPACE_URL, uuid4, uuid5

from PIL import Image
from sqlalchemy import select
from sqlalchemy.orm import Session

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import app.workers.quality_tasks as quality_tasks  # noqa: E402
from app.core.config import get_settings  # noqa: E402
from app.core.runtime_config import get_effective_config, invalidate_cache  # noqa: E402
from app.core.storage import StorageDownload, StorageObject, build_storage  # noqa: E402
from app.core.tenancy import DEFAULT_TENANT_ID  # noqa: E402
from app.db import models as db_models  # noqa: E402
from app.db.session import SessionLocal  # noqa: E402
from app.domains.ai_models.models import AiModelConfig  # noqa: E402
from app.domains.ai_models.service import AiModelService  # noqa: E402
from app.domains.rendering.config_freeze import (  # noqa: E402
    QUALITY_VLM_READY,
    build_renderer_config_snapshot,
)
from app.domains.rendering.pipeline import RenderPipeline  # noqa: E402
from app.domains.rendering.schemas import RenderJobStatus, RenderSceneStatus  # noqa: E402
from app.domains.rendering.semantic_quality import SemanticQualityReportV1  # noqa: E402
from app.domains.scenes.freezing import freeze_job_scenes  # noqa: E402
from app.domains.styles.seed import seed_default_style_templates  # noqa: E402
from app.integrations.ai_render.base import AiRenderRequest, AiRenderResult  # noqa: E402
from app.integrations.ai_render.factory import build_ai_renderer_from_model  # noqa: E402
from app.integrations.quality_vlm.base import QualityVlmResult  # noqa: E402

API_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_MANIFEST = API_ROOT / "eval" / "manifests" / "q3-pilot-30-v1.json"
FIXTURES_DIR = API_ROOT / "eval" / "fixtures" / "generated"
PILOT_USER_OPENID = "q3-shadow-pilot-runner"


class Q3PilotRunError(RuntimeError):
    """Pilot 的输入、配置或运行结果不满足可审计要求。"""


@dataclass(frozen=True)
class PilotCase:
    case_id: str
    output_index: int
    fixture_path: Path
    style_code: str
    room_type: str


class _MemoryStorage:
    """fake 模式的对象存储，覆盖 pipeline 与 quality worker 的读写边界。"""

    def __init__(self) -> None:
        self.objects: dict[str, tuple[str, bytes]] = {}

    def open_object(self, path: str) -> StorageDownload:
        content_type, content = self.objects[path]
        return StorageDownload(io.BytesIO(content), content_type, len(content))

    def put_json(self, path: str, data: Any) -> StorageObject:
        return self.put_bytes(
            path, "application/json", json.dumps(data, sort_keys=True).encode("utf-8")
        )

    def put_bytes(
        self, path: str, content_type: str, data: bytes, *, public_read: bool = False
    ) -> StorageObject:
        self.objects[path] = (content_type, data)
        return StorageObject(path, f"https://pilot.local/{path}", content_type, len(data))

    def signed_url(self, path: str, expires_seconds: int) -> str:
        if path not in self.objects:
            raise KeyError(path)
        return f"https://pilot.local/{path}?expires={expires_seconds}"


class _FakeRenderer:
    protocol = "ali_multimodal"

    def render_scene(self, request: AiRenderRequest) -> AiRenderResult:
        seed = int(hashlib.sha256(request.scene_id.encode("utf-8")).hexdigest()[:6], 16)
        image = Image.new("RGB", (1024, 1024), (seed % 255, (seed // 7) % 255, 148))
        image.paste((245, 245, 245), (120, 120, 900, 900))
        output = io.BytesIO()
        image.save(output, format="PNG")
        return AiRenderResult(
            image_url=f"fake://{request.scene_id}",
            image_bytes=output.getvalue(),
            mime_type="image/png",
            width=1024,
            height=1024,
            provider_request_id=f"fake-render-{request.scene_id}",
            usage_json={"mode": "fake"},
        )


class _FakeQualityAdapter:
    def evaluate(self, request: Any) -> QualityVlmResult:
        return QualityVlmResult(
            report=SemanticQualityReportV1(
                room_type_match=True,
                visible_opening_recall=1.0,
                unexpected_opening_count=0,
                opening_position_match=True,
                core_furniture_recall=1.0,
                furniture_position_match=True,
                camera_composition_match=True,
                wireframe_or_placeholder_detected=False,
                severe_structure_drift=False,
                aesthetic_score=0.8,
                confidence=0.9,
                issues=(),
                decision="PASS",
                unknown_reason=None,
            ),
            provider_request_id="fake-quality-vlm",
            usage_json={"image_count": len(request.images), "mode": "fake"},
            response_hash=hashlib.sha256(b"fake-quality-vlm-pass-v1").hexdigest(),
        )


def _read_fixture_cases(
    manifest_path: Path,
    *,
    expected_schema_version: str,
    expected_output_count: int,
    run_name: str,
) -> list[PilotCase]:
    """读取冻结 manifest 并展开为可物化的独立 generation 输出。"""
    document = json.loads(manifest_path.read_text(encoding="utf-8"))
    if document.get("schema_version") != expected_schema_version:
        raise Q3PilotRunError(f"{run_name} manifest schema_version 不受支持")
    cases: list[PilotCase] = []
    fixtures_root = FIXTURES_DIR.resolve()
    for entry in document.get("cases", []):
        case_id = entry.get("case_id") if isinstance(entry, dict) else None
        output_count = entry.get("outputs_per_case") if isinstance(entry, dict) else None
        strata = entry.get("strata") if isinstance(entry, dict) else None
        if not isinstance(case_id, str) or not isinstance(output_count, int) or output_count < 1:
            raise Q3PilotRunError(f"{run_name} manifest case 身份或输出数无效")
        if not isinstance(strata, dict):
            raise Q3PilotRunError(f"{run_name} manifest case 缺少 strata: {case_id}")
        room_type = strata.get("space_type")
        style_code = strata.get("style")
        fixture_ref = entry.get("fixture_path")
        fixture_path = (
            (API_ROOT / "eval" / fixture_ref).resolve()
            if isinstance(fixture_ref, str)
            else FIXTURES_DIR / f"{case_id}.json"
        )
        if (
            not isinstance(room_type, str)
            or not isinstance(style_code, str)
            or not fixture_path.is_relative_to(fixtures_root)
            or not fixture_path.is_file()
        ):
            raise Q3PilotRunError(f"{run_name} case 无法物化 fixture: {case_id}")
        cases.extend(
            PilotCase(case_id, output_index, fixture_path, style_code, room_type)
            for output_index in range(output_count)
        )
    if len(cases) != expected_output_count:
        raise Q3PilotRunError(
            f"{run_name} 必须恰好为 {expected_output_count} 个输出，实际 {len(cases)}"
        )
    return cases


def _read_cases(manifest_path: Path) -> list[PilotCase]:
    return _read_fixture_cases(
        manifest_path,
        expected_schema_version="eval-manifest-v1",
        expected_output_count=30,
        run_name="pilot",
    )


def _slug(value: str) -> str:
    normalized = re.sub(r"[^a-z0-9-]+", "-", value.lower()).strip("-")
    if not normalized:
        raise Q3PilotRunError("run label 不能为空")
    return normalized[:36]


def _positive_price(value: Any) -> bool:
    if isinstance(value, dict):
        return any(_positive_price(item) for item in value.values())
    if isinstance(value, bool) or value is None:
        return False
    try:
        return Decimal(str(value)) > 0
    except Exception:
        return False


def _clone_model(
    db_session: Session, *, source: AiModelConfig, tenant_id: str, default: bool
) -> AiModelConfig:
    existing = db_session.scalar(
        select(AiModelConfig).where(
            AiModelConfig.tenant_id == tenant_id, AiModelConfig.name == source.name
        )
    )
    if existing is not None:
        if existing.model_id != source.model_id or existing.protocol != source.protocol:
            raise Q3PilotRunError(f"隔离模型配置漂移: {source.name}")
        return existing
    clone = AiModelConfig(
        id=str(uuid4()), tenant_id=tenant_id, name=source.name,
        provider_preset=source.provider_preset, protocol=source.protocol,
        endpoint_mode=source.endpoint_mode, endpoint=source.endpoint,
        model_id=source.model_id, api_key_ciphertext=source.api_key_ciphertext,
        parameters_json=dict(source.parameters_json or {}), is_default=default,
        verification_status=source.verification_status,
        last_tested_at=source.last_tested_at, last_test_message=source.last_test_message,
    )
    db_session.add(clone)
    db_session.flush()
    return clone


def _prepare_isolated_tenant(db_session: Session, *, source_tenant_id: str, label: str) -> str:
    source_effective = get_effective_config(db_session, source_tenant_id)
    quality_name = source_effective.render_quality_model_name.strip()
    if not quality_name:
        raise Q3PilotRunError("源租户未配置 render_quality_model_name")
    source_models = AiModelService(db_session)
    default_model = source_models.get_default_entity(tenant_id=source_tenant_id)
    quality_model = source_models.get_entity_by_name(
        tenant_id=source_tenant_id, name=quality_name
    )
    pilot_tenant_id = f"q3-pilot-{_slug(label)}"
    # 隔离租户必须在 tenants 表存在——plan_only 恢复决策的 FK 要求租户行
    # (此前只克隆模型配置不建行,plan_only 写 render_recovery_decisions 时 FK 违约)。
    if db_session.get(db_models.Tenant, pilot_tenant_id) is None:
        db_session.add(
            db_models.Tenant(id=pilot_tenant_id, code=pilot_tenant_id, name=f"pilot {label}")
        )
        db_session.flush()
    _clone_model(db_session, source=default_model, tenant_id=pilot_tenant_id, default=True)
    pilot_quality = _clone_model(
        db_session, source=quality_model, tenant_id=pilot_tenant_id, default=False
    )
    config = db_session.scalar(
        select(db_models.AdminConfig).where(
            db_models.AdminConfig.tenant_id == pilot_tenant_id,
            db_models.AdminConfig.key == "rendering",
        )
    )
    source_config = db_session.scalar(
        select(db_models.AdminConfig).where(
            db_models.AdminConfig.tenant_id == source_tenant_id,
            db_models.AdminConfig.key == "rendering",
        )
    )
    values = dict(source_config.value_json if source_config is not None else {})
    values["render_quality_model_name"] = pilot_quality.name
    if config is None:
        config = db_models.AdminConfig(
            id=str(uuid4()), tenant_id=pilot_tenant_id, key="rendering", value_json=values
        )
        db_session.add(config)
    else:
        config.value_json = values
    db_session.commit()
    invalidate_cache(pilot_tenant_id)
    return pilot_tenant_id


def _pilot_user(db_session: Session) -> db_models.User:
    user = db_session.scalar(
        select(db_models.User).where(db_models.User.openid == PILOT_USER_OPENID)
    )
    if user is None:
        user = db_models.User(
            id=str(uuid5(NAMESPACE_URL, PILOT_USER_OPENID)), openid=PILOT_USER_OPENID
        )
        db_session.add(user)
        db_session.commit()
    return user


def _style_template(db_session: Session, style_code: str) -> db_models.StyleTemplate:
    seed_default_style_templates(db_session)
    compatible = {
        "log_wood": "warm_wood", "new_chinese": "light_luxury", "cream": "modern_minimal",
        "modern_minimal": "modern_minimal",
    }
    code = compatible.get(style_code, "modern_minimal")
    template = db_session.scalar(
        select(db_models.StyleTemplate).where(db_models.StyleTemplate.code == code)
    )
    if template is None:
        raise Q3PilotRunError(f"缺少 pilot 样式模板: {code}")
    return template


def _materialize_job(
    db_session: Session, *, tenant_id: str, user: db_models.User, case: PilotCase, label: str
) -> db_models.RenderJob:
    fixture = json.loads(case.fixture_path.read_text(encoding="utf-8"))
    rooms = fixture.get("rooms")
    target_room = next(
        (room for room in rooms if room.get("roomType") == case.room_type), None
    ) if isinstance(rooms, list) else None
    if not isinstance(target_room, dict) or not isinstance(target_room.get("roomId"), str):
        raise Q3PilotRunError(f"fixture 没有目标空间: {case.case_id}")
    idempotency_key = f"q3pilot:{_slug(label)}:{case.case_id}:{case.output_index}"
    existing = db_session.scalar(
        select(db_models.RenderJob).where(
            db_models.RenderJob.user_id == user.id,
            db_models.RenderJob.idempotency_key == idempotency_key,
        )
    )
    if existing is not None:
        return existing
    floor = db_models.FloorPlanSnapshot(
        id=str(uuid4()), source_plan_id=f"q3-{case.case_id}-{case.output_index}",
        city="eval", community_name="q3-pilot", name=case.case_id,
        area_square_meters=Decimal("50.00"), room_summary=case.room_type,
    )
    structure = db_models.StructureSnapshot(
        id=str(uuid4()), floor_plan_snapshot_id=floor.id, rooms=fixture["rooms"],
        walls=fixture.get("walls", []), openings=fixture.get("openings", []),
        element_mesh_summary=fixture.get("elements", []),
    )
    template = _style_template(db_session, case.style_code)
    job = db_models.RenderJob(
        id=str(uuid4()), tenant_id=tenant_id, user_id=user.id,
        floor_plan_snapshot_id=floor.id, structure_snapshot_id=structure.id,
        style_template_id=template.id, idempotency_key=idempotency_key,
        status=RenderJobStatus.CREATED.value,
        renderer_config_snapshot_json=build_renderer_config_snapshot(db_session, tenant_id),
    )
    scene = db_models.RenderScene(
        id=str(uuid4()), render_job_id=job.id, room_type=case.room_type,
        structure_room_id=target_room["roomId"], status=RenderSceneStatus.PENDING.value,
    )
    db_session.add_all((floor, structure, job, scene))
    db_session.flush()
    freeze_job_scenes(
        db_session, job=job, structure_snapshot=structure, style_template=template, scenes=[scene]
    )
    db_session.commit()
    return job


def _asset_for_job(
    db_session: Session, job: db_models.RenderJob
) -> tuple[db_models.RenderScene, db_models.RenderAsset]:
    scene = db_session.scalar(
        select(db_models.RenderScene).where(
            db_models.RenderScene.render_job_id == job.id
        )
    )
    if scene is None:
        raise Q3PilotRunError(f"pilot job 缺少 scene: {job.id}")
    asset = db_session.scalar(
        select(db_models.RenderAsset).where(
            db_models.RenderAsset.render_scene_id == scene.id,
            db_models.RenderAsset.status == "selected",
        )
    )
    if asset is None:
        raise Q3PilotRunError(f"pilot generation 未产出 selected asset: {job.id}")
    return scene, asset


def _run_case(
    db_session: Session, *, job: db_models.RenderJob, tenant_id: str, mode: str, storage: Any,
    render_mode_override: str | None = None,
) -> tuple[db_models.RenderScene, db_models.RenderAsset]:
    snapshot = job.renderer_config_snapshot_json or {}
    recovery = snapshot.get("recovery") if isinstance(snapshot, dict) else None
    recovery_mode = recovery.get("mode") if isinstance(recovery, dict) else None
    terminal_failed_result: tuple[db_models.RenderScene, db_models.RenderAsset] | None = None
    if job.status == RenderJobStatus.FAILED.value:
        failed_scene = db_session.scalar(
            select(db_models.RenderScene).where(
                db_models.RenderScene.render_job_id == job.id
            )
        )
        existing_asset = (
            db_session.scalar(
                select(db_models.RenderAsset).where(
                    db_models.RenderAsset.render_scene_id == failed_scene.id
                ).order_by(db_models.RenderAsset.created_at.desc()).limit(1)
            )
            if failed_scene is not None
            else None
        )
        if failed_scene is not None and existing_asset is None:
            # 仅用于隔离 pilot：修复 runner/链路后重试旧系统失败，不重用或删除旧 attempt。
            failed_scene.status = RenderSceneStatus.PENDING.value
            failed_scene.failure_reason = None
            failed_scene.failure_code = None
            failed_scene.failure_origin = None
            job.status = RenderJobStatus.QUEUED.value
            job.failure_summary = None
            db_session.commit()
        elif failed_scene is not None and existing_asset is not None:
            terminal_failed_result = (failed_scene, existing_asset)
    if job.status == RenderJobStatus.SUCCEEDED.value:
        scene, asset = _asset_for_job(db_session, job)
    elif terminal_failed_result is not None:
        # execute 终态失败仍是固定集有效样本。续跑直接复用既有候选，禁止再次
        # 进入渲染或 Q3，避免为同一基础输出重复付费。
        scene, asset = terminal_failed_result
    else:
        scene, asset = None, None
    if scene is None or asset is None:
        if mode == "real":
            model = AiModelService(db_session).get_default_entity(tenant_id=tenant_id)
            renderer = build_ai_renderer_from_model(model)
        else:
            renderer = _FakeRenderer()
        RenderPipeline(
            db_session=db_session, renderer=renderer, storage=storage,
            model_snapshot=dict(snapshot.get("model") or {}),
            control_map_style=str(snapshot.get("control_map_style") or "lineart"),
            furniture_control_style=str(snapshot.get("furniture_control_style") or "none"),
            # render_mode 可被 run_pilot 的 render_mode_override 覆盖（对照实验：
            # reference vs edit 同 case 对比线框残留）。默认仍取冻结快照。
            render_mode=render_mode_override or str(snapshot.get("render_mode") or "reference"),
            # 评测跑批：线框图落库 + Q2/Q3 shadow 记录（采集真实失败模式供 Q3 评测），
            # 不做落库前硬拒绝。生产 worker 不传此参数，默认保持硬拒绝。
            wireframe_delivery_gate=False,
        ).run(job.id)
        db_session.expire_all()
        job = db_session.get(db_models.RenderJob, job.id)
        if job is None:
            raise Q3PilotRunError("pilot job 在渲染后消失")
        scene = db_session.scalar(
            select(db_models.RenderScene).where(
                db_models.RenderScene.render_job_id == job.id
            )
        )
        # execute candidate-first 下,裁决失败的场景只有 candidate 没有 selected;
        # 失败的 case 也是有效盲评样本(决策 FAIL 的候选),取 candidate 继续质量评测,
        # 不中断整个跑批。
        asset = db_session.scalar(
            select(db_models.RenderAsset).where(
                db_models.RenderAsset.render_scene_id == scene.id,
            ).order_by(db_models.RenderAsset.created_at.desc()).limit(1)
        )
        if asset is None:
            raise Q3PilotRunError(f"pilot 场景无候选/选中资产: {job.id}")
    if recovery_mode == "execute":
        # candidate-first pipeline 已对每个候选同步完成 Q0-Q3 并把报告写入恢复
        # 决策 provenance。runner 再调用一次会重复付费，且可能试图替换已被
        # 不可变决策引用的 UNKNOWN 报告。
        return scene, asset
    original_factory = quality_tasks.build_quality_vlm_adapter
    if mode == "fake":
        quality_tasks.build_quality_vlm_adapter = lambda **_: _FakeQualityAdapter()
    try:
        quality_tasks.run_quality_evaluation(
            {"tenant_id": tenant_id, "render_scene_id": scene.id, "render_asset_id": asset.id},
            db_session=db_session, storage=storage,
        )
    finally:
        quality_tasks.build_quality_vlm_adapter = original_factory
    return scene, asset


def _set_tenant_recovery_mode(db_session: Session, tenant_id: str, mode: str) -> None:
    """给隔离租户写 recovery.mode 配置(plan_only/execute 评测用)。"""
    config = db_session.scalar(
        select(db_models.AdminConfig).where(
            db_models.AdminConfig.tenant_id == tenant_id,
            db_models.AdminConfig.key == "rendering",
        )
    )
    values = dict(config.value_json if config is not None else {})
    values["render_recovery_mode"] = mode
    if config is None:
        config = db_models.AdminConfig(
            id=str(uuid4()), tenant_id=tenant_id, key="rendering", value_json=values
        )
        db_session.add(config)
    else:
        config.value_json = values
    db_session.commit()
    invalidate_cache(tenant_id)


def _set_job_recovery_mode(db_session: Session, job: db_models.RenderJob, mode: str) -> None:
    """建单后改写冻结快照的 recovery.mode(不经重新建单)。"""
    snapshot = dict(job.renderer_config_snapshot_json or {})
    recovery = dict(snapshot.get("recovery") or {})
    recovery["mode"] = mode
    snapshot["recovery"] = recovery
    job.renderer_config_snapshot_json = snapshot
    db_session.commit()


def _require_real_ready(db_session: Session, tenant_id: str) -> None:
    snapshot = build_renderer_config_snapshot(db_session, tenant_id)
    quality = snapshot.get("quality_vlm") if isinstance(snapshot, dict) else None
    if not isinstance(quality, dict) or quality.get("status") != QUALITY_VLM_READY:
        raise Q3PilotRunError("Q3 Quality VLM 未处于 ready 状态")
    model = quality.get("model") if isinstance(quality.get("model"), dict) else {}
    if not _positive_price(model.get("unit_price")):
        raise Q3PilotRunError("Q3 Quality VLM unit_price 未确认或为 0，拒绝生成失真成本证据")


def run_pilot(
    *, manifest_path: Path, output_dir: Path, source_tenant_id: str, label: str, mode: str,
    render_mode_override: str | None = None,
    recovery_mode_override: str | None = None,
    no_isolate: bool = False,
) -> Path:
    cases = _read_cases(manifest_path)
    db_session = SessionLocal()
    try:
        if mode == "real":
            _require_real_ready(db_session, source_tenant_id)
        if no_isolate:
            # 不隔离:直接用源租户(execute 评测需要稳定实体 hash,隔离克隆会让准入
            # hash 失效;系统未上线,评测可直接用 system_default)。
            tenant_id = source_tenant_id
        else:
            tenant_id = _prepare_isolated_tenant(
                db_session, source_tenant_id=source_tenant_id, label=label
            )
        if recovery_mode_override is not None:
            _set_tenant_recovery_mode(db_session, tenant_id, recovery_mode_override)
        if mode == "real":
            _require_real_ready(db_session, tenant_id)
            storage: Any = build_storage(get_settings())
        else:
            storage = _MemoryStorage()
        user = _pilot_user(db_session)
        bindings: list[dict[str, Any]] = []
        for case in cases:
            job = _materialize_job(
                db_session, tenant_id=tenant_id, user=user, case=case, label=label
            )
            if recovery_mode_override is not None:
                _set_job_recovery_mode(db_session, job, recovery_mode_override)
            scene, asset = _run_case(
                db_session, job=job, tenant_id=tenant_id, mode=mode, storage=storage,
                render_mode_override=render_mode_override,
            )
            bindings.append({
                "case_id": case.case_id, "output_index": case.output_index,
                "render_asset_id": asset.id,
                "attempt_alias": f"q3-pilot-{case.case_id}-{case.output_index}",
            })
        output_dir.mkdir(parents=True, exist_ok=True)
        bindings_path = output_dir / "bindings.json"
        bindings_path.write_text(json.dumps({
            "schema_version": "q3-pilot-bindings-v1", "run_label": label,
            "tenant_id": tenant_id, "mode": mode, "bindings": bindings,
        }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return bindings_path
    finally:
        db_session.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="执行 30 输出 Q3 shadow pilot")
    parser.add_argument("--label", required=True, help="隔离 run 标签")
    parser.add_argument("--mode", choices=("fake", "real"), default="fake")
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument("--tenant-id", default=DEFAULT_TENANT_ID)
    parser.add_argument("--out", type=Path, default=API_ROOT / "runs" / "q3" / "pilot")
    parser.add_argument("--execute", action="store_true", help="实际写入隔离 pilot 数据并执行调用")
    parser.add_argument(
        "--render-mode", choices=("reference", "edit"), default=None,
        help="覆盖冻结快照的 render_mode（对照实验：reference vs edit 对比线框残留）",
    )
    parser.add_argument(
        "--recovery-mode", choices=("off", "plan_only", "execute"), default=None,
        help="覆盖隔离租户与 job 冻结快照的 recovery.mode（阶段 C execute 准入评测用）",
    )
    parser.add_argument(
        "--no-isolate", action="store_true",
        help="不建隔离租户,直接用源租户跑(execute 评测需要稳定实体 hash)",
    )
    args = parser.parse_args()
    cases = _read_cases(args.manifest)
    if not args.execute:
        print(f"[q3-shadow-pilot] dry-run: {len(cases)} outputs validated; add --execute to run")
        return
    bindings = run_pilot(
        manifest_path=args.manifest, output_dir=args.out, source_tenant_id=args.tenant_id,
        label=args.label, mode=args.mode, render_mode_override=args.render_mode,
        recovery_mode_override=args.recovery_mode, no_isolate=args.no_isolate,
    )
    print(f"[q3-shadow-pilot] {args.mode} {len(cases)} outputs -> {bindings}")


if __name__ == "__main__":
    main()
