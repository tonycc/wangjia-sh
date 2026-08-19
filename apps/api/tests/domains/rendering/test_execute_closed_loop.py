"""阶段 C execute 闭环测试：repair/A2 candidate -> 真实 Q0 -> 不报对账错误。

钉住第三/四轮审核发现的 Q0 对账问题不再复发：
- repair B 继承源 generation A 的 Q0 上下文(render_input_hash/control_maps_sent),
  不报 QUALITY_INPUT_HASH_MISMATCH / QUALITY_INPUT_CONTROL_MAP_MISMATCH;
- A2 派生机位经 camera_for_room 推导,重建 bundle hash 与 Q0 回放一致,
  不报 QUALITY_INPUT_BUNDLE_MISMATCH;
- repair/A2 candidate 落库带完整 Q0 上下文,不报 QUALITY_INPUT_PROVENANCE_MISSING。
"""

from __future__ import annotations

import pytest
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import Session, sessionmaker

import app.workers.quality_tasks as quality_tasks
from app.core import secret_crypto
from app.db import models as db_models
from app.db.base import Base
from app.domains.ai_models.models import AiModelConfig
from app.domains.rendering import error_codes
from app.domains.rendering.pipeline import RenderPipeline
from app.domains.rendering.recovery_contracts import RepairRegionV1
from app.integrations.ai_render.base import AiRenderRequest
from tests.helpers.rendering import frozen_pipeline_kwargs
from tests.workers.test_quality_tasks import (
    TENANT_ID,
    PngRenderAdapter,
    _MemStorage,
    _render_one_asset,
)

Q0_MISMATCH_CODES = {
    error_codes.QUALITY_INPUT_HASH_MISMATCH,
    error_codes.QUALITY_INPUT_CONTROL_MAP_MISMATCH,
    error_codes.QUALITY_INPUT_BUNDLE_MISMATCH,
    error_codes.QUALITY_INPUT_PROVENANCE_MISSING,
}


@pytest.fixture
def db_session() -> Session:
    engine = create_engine("sqlite:///:memory:")
    event.listens_for(engine, "connect")(
        lambda dbapi_conn, _: dbapi_conn.execute("PRAGMA foreign_keys=ON")
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
    session = factory()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture(autouse=True)
def _bind_sessionlocal(db_session: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(quality_tasks, "SessionLocal", lambda: db_session)


@pytest.fixture(autouse=True)
def _seed_default_model(db_session: Session) -> None:
    if db_session.get(db_models.Tenant, TENANT_ID) is None:
        db_session.add(db_models.Tenant(id=TENANT_ID, code=TENANT_ID, name="closed-loop tenant"))
    if db_session.get(AiModelConfig, "model-quality-worker") is None:
        db_session.add(
            AiModelConfig(
                id="model-quality-worker",
                tenant_id=TENANT_ID,
                name="Default quality worker",
                provider_preset="aliyun",
                protocol="ali_multimodal",
                endpoint_mode="base_url",
                endpoint="https://api.example.com/v1",
                model_id="wan2.7-image-pro",
                api_key_ciphertext=secret_crypto.encrypt("stored-key"),
                parameters_json={"image_size": "1024x1024"},
                is_default=True,
                verification_status="passed",
            )
        )
    db_session.commit()


@pytest.fixture
def user(db_session: Session) -> db_models.User:
    user = db_models.User(id="user-closed-loop", openid="openid-closed-loop")
    db_session.add(user)
    db_session.commit()
    return user


@pytest.fixture
def storage() -> _MemStorage:
    return _MemStorage()


def _region(source: db_models.RenderAsset) -> RepairRegionV1:
    return RepairRegionV1(
        target_object_id="slot-sofa",
        source="instance_expected",
        source_asset_content_hash=source.content_hash or ("a" * 64),
        normalized_bbox=(0.1, 0.1, 0.3, 0.3),
        pixel_bbox=(102, 102, 307, 307),
        source_width=source.width or 1024,
        source_height=source.height or 1024,
        padding_policy_version="repair-padding-v1",
    )


def _q0_error_issues_for(db_session, asset_id: str) -> list[str]:
    """Q0 报告的 **error 级** issue code(selected_asset_id 的 warning 级
    中间态观察项不计——candidate-first 下被评测 candidate 本就不是当前 selected)。"""
    report = db_session.scalar(
        select(db_models.RenderQualityReport).where(
            db_models.RenderQualityReport.render_asset_id == asset_id,
            db_models.RenderQualityReport.report_type == "deterministic",
        )
    )
    if report is None:
        return []
    return [
        entry["code"]
        for entry in (report.issues_json or [])
        if entry.get("severity") == "error"
    ]


def test_repair_candidate_passes_q0_without_mismatch(db_session, user, storage) -> None:
    """repair B candidate -> 真实 Q0 -> 不报 hash/control_map/bundle/provenance mismatch。"""
    graph = _render_one_asset(db_session, user, storage)
    scene = graph["scene"]
    source = graph["asset"]

    pipeline = RenderPipeline(
        db_session=db_session, renderer=PngRenderAdapter(), storage=storage,
        repairer=PngRenderAdapter(), repairer_snapshot={"protocol": "ali_multimodal"},
        **frozen_pipeline_kwargs(scene.render_job),
    )
    b_id = pipeline._run_paid_repair(scene, "tok-closed", source.id, _region(source))

    repaired = db_session.get(db_models.RenderAsset, b_id)
    assert repaired is not None
    source_provenance = source.provenance_manifest_json or {}
    repaired_provenance = repaired.provenance_manifest_json or {}
    assert repaired_provenance.get("control_maps_sent_schema_version") == (
        source_provenance.get("control_maps_sent_schema_version")
    )
    assert repaired_provenance.get("control_maps_sent") == source_provenance.get(
        "control_maps_sent"
    )

    # 真实 Q0 评测 repair B。
    quality_tasks.run_quality_evaluation(
        {"tenant_id": TENANT_ID, "render_scene_id": scene.id, "render_asset_id": b_id},
        db_session=db_session, storage=storage,
    )

    issues = _q0_error_issues_for(db_session, b_id)
    mismatches = [code for code in issues if code in Q0_MISMATCH_CODES]
    assert mismatches == [], f"repair B Q0 对账错误: {mismatches} (全部 issue: {issues})"


def test_regenerate_candidate_passes_q0_without_bundle_mismatch_derived_camera(
    db_session, user, storage
) -> None:
    """A2 candidate(默认派生机位)-> 真实 Q0 -> 不报 bundle/hash/provenance mismatch。"""
    graph = _render_one_asset(db_session, user, storage)
    scene = graph["scene"]
    pipeline = RenderPipeline(
        db_session=db_session, renderer=PngRenderAdapter(), storage=storage,
        **frozen_pipeline_kwargs(scene.render_job),
    )
    a2_id = pipeline._run_paid_regenerate(scene, "tok-closed", "prompt_delta")

    quality_tasks.run_quality_evaluation(
        {"tenant_id": TENANT_ID, "render_scene_id": scene.id, "render_asset_id": a2_id},
        db_session=db_session, storage=storage,
    )

    issues = _q0_error_issues_for(db_session, a2_id)
    mismatches = [code for code in issues if code in Q0_MISMATCH_CODES]
    assert mismatches == [], f"A2 Q0 对账错误: {mismatches} (全部 issue: {issues})"


def test_paid_regenerate_sends_frozen_negative_prompt_to_provider(
    db_session, user, storage
) -> None:
    """A2 必须把冻结 negative_prompt 发给供应商，不能只写入 RenderAttempt。"""
    from app.domains.scenes.service import SceneSpecSnapshotService

    graph = _render_one_asset(db_session, user, storage)
    scene = graph["scene"]
    captured: list[AiRenderRequest] = []

    class CapturingRenderer(PngRenderAdapter):
        def render_scene(self, request: AiRenderRequest):
            captured.append(request)
            return super().render_scene(request)

    pipeline = RenderPipeline(
        db_session=db_session, renderer=CapturingRenderer(), storage=storage,
        **frozen_pipeline_kwargs(scene.render_job),
    )
    pipeline._run_paid_regenerate(scene, "tok-closed", "prompt_delta")

    assert captured, "A2 应向供应商发出渲染请求"
    spec = SceneSpecSnapshotService(db_session).load_spec(
        tenant_id=TENANT_ID,
        snapshot_id=scene.scene_spec_snapshot_id,
    )
    assert captured[0].negative_prompt == spec.design.frozen_negative_prompt
    assert captured[0].negative_prompt
