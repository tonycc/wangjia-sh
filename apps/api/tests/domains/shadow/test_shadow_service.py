"""SHADOW-001 run/case 模型、同源/租户隔离、幂等、状态机、insert-only 审计测试。

覆盖四轮代码审核修复：指标非有限/分母完整性、同源与租户校验、封存仅限
EVALUATING、封存从证据复算决策并把 canonical report **写入对象存储并校验**、
PBR 同源链闭合（attempt/report identity 一致）、结构/时延缺失证据区分 unknown
与失败、可审计盲评（评分人 ID/唯一/配对/seed/封存）与隔离/夹具证据引用。
"""

from __future__ import annotations

import hashlib
import io
import json
from decimal import Decimal

import pytest
from sqlalchemy import create_engine, inspect
from sqlalchemy.orm import Session, sessionmaker

from app.core.storage import (
    StorageBackendError,
    StorageDownload,
    StorageObject,
    StorageObjectNotFoundError,
)
from app.db import models as db_models
from app.db.base import Base
from app.domains.rendering.pbr_quality import PbrQualityReportV1
from app.domains.shadow.aggregation import aggregate_run_metrics
from app.domains.shadow.reconciliation import ShadowEvidenceReconciler
from app.domains.shadow.schemas import (
    ShadowCaseStatus,
    ShadowEvaluationConfigV1,
    ShadowEvaluationDecision,
    ShadowRunStatus,
    frozen_shadow_config,
)
from app.domains.shadow.service import (
    ShadowCaseTransitionError,
    ShadowEvaluationService,
    ShadowInputValidationError,
    ShadowRunActiveExistsError,
    ShadowRunNotReadyError,
    ShadowRunSealedError,
    ShadowRunTransitionError,
)

TENANT = "tenant-default"
RUBRIC = "blind-eval-rubric-v1"
SEED = 20260722


def _hash(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


# ---------------------------------------------------------------------------
# In-memory Storage fake
# ---------------------------------------------------------------------------


class FakeStorage:
    def __init__(self, *, fail_put: bool = False, streaming_body: bool = False) -> None:
        self.objects: dict[str, bytes] = {}
        self.fail_put = fail_put
        self.streaming_body = streaming_body

    def put_bytes(self, path, content_type, data, *, public_read=False) -> StorageObject:
        if self.fail_put:
            raise StorageBackendError("simulated storage failure")
        self.objects[path] = bytes(data)
        return StorageObject(
            path=path,
            url=f"https://cdn.test/{path}",
            content_type=content_type,
            size_bytes=len(data),
        )

    def open_object(self, path) -> StorageDownload:
        if path not in self.objects:
            raise StorageObjectNotFoundError(path)
        data = self.objects[path]
        body = io.BytesIO(data) if self.streaming_body else data
        return StorageDownload(body=body, content_type="application/json", content_length=len(data))

    def put_json(self, path, data) -> StorageObject:
        import json

        return self.put_bytes(path, "application/json", json.dumps(data).encode())

    def signed_url(self, path, expires_seconds) -> str:
        return f"https://cdn.test/{path}?expires={expires_seconds}"


# ---------------------------------------------------------------------------
# PBR 质量报告（绑定场景身份）
# ---------------------------------------------------------------------------


def _pbr_report(
    snapshot_id, snapshot_hash, package_hash, renderer_hash, bundle_hash, result="PASS"
) -> PbrQualityReportV1:
    return PbrQualityReportV1(
        quality_config_hash="0" * 64,
        scene_spec_snapshot_id=snapshot_id,
        scene_spec_content_hash=snapshot_hash,
        package_content_hash=package_hash,
        renderer_config_hash=renderer_hash,
        bundle_manifest_hash=bundle_hash,
        compiler_version="scene-compiler-v1",
        checks=[],
        result=result,
        hard_fail_count=0 if result == "PASS" else 1,
        warning_count=0,
    )


@pytest.fixture
def db_session() -> Session:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine, autoflush=False, autocommit=False)()
    try:
        yield session
    finally:
        session.close()


def _add_scene(
    db,
    *,
    scene_id,
    snapshot_id,
    snapshot_hash,
    room_type,
    suffix,
    ai_duration_ms=12000,
    pbr_duration_ms=45000,
    ai_usage_cost="1.5",
    pbr_result="PASS",
):
    """创建正式 scene 及两臂证据；PBR render/quality/asset/report 共享同一
    snapshot/package/renderer/asset 身份（闭合同源链）。"""
    package_hash = _hash(f"package-{suffix}")
    renderer_hash = _hash(f"renderer-{suffix}")
    bundle_hash = _hash(f"bundle-{suffix}")
    pbr_asset_id = f"asset-pbr-{suffix}"
    report = _pbr_report(
        snapshot_id, snapshot_hash, package_hash, renderer_hash, bundle_hash, pbr_result
    )
    report_hash = report.content_hash()

    snapshot = db_models.SceneSpecSnapshot(
        id=snapshot_id,
        tenant_id=TENANT,
        structure_snapshot_id="struct-1",
        target_room_id=room_type,
        schema_version=1,
        canonical_rules_version="scene-defaults-v1",
        content_hash=snapshot_hash,
        canonical_json="{}",
        revision=0,
    )
    scene = db_models.RenderScene(
        id=scene_id,
        render_job_id="job-1",
        room_type=room_type,
        scene_spec_snapshot_id=snapshot_id,
        status="SUCCEEDED",
    )
    ai_attempt = db_models.RenderAttempt(
        id=f"att-ai-{suffix}",
        render_scene_id=scene_id,
        attempt_type="generation",
        attempt_no=1,
        status="SUCCEEDED",
        duration_ms=ai_duration_ms,
        usage_json={"cost": ai_usage_cost},
        unit_price_snapshot_json={"price_per_unit": "0.015"},
        asset_id=f"asset-ai-{suffix}",
    )
    ai_asset = db_models.RenderAsset(
        id=f"asset-ai-{suffix}",
        render_scene_id=scene_id,
        image_url=f"https://cdn.test/ai-{suffix}.png",
        width=1024,
        height=1024,
        status="selected",
        variant="ai_enhanced",
    )
    pbr_render = db_models.RenderAttempt(
        id=f"att-pbr-{suffix}",
        render_scene_id=scene_id,
        attempt_type="pbr_render",
        attempt_no=1,
        status="SUCCEEDED",
        duration_ms=pbr_duration_ms,
        input_hash=package_hash,
        renderer_config_hash=renderer_hash,
        asset_id=pbr_asset_id,
        output_manifest_hash=bundle_hash,
    )
    pbr_quality = db_models.RenderAttempt(
        id=f"att-q-{suffix}",
        render_scene_id=scene_id,
        attempt_type="quality_check",
        attempt_no=1,
        status="SUCCEEDED",
        input_hash=bundle_hash,
        renderer_config_hash=report.quality_config_hash,
        asset_id=pbr_asset_id,
        output_manifest_hash=report_hash,
    )
    pbr_asset = db_models.RenderAsset(
        id=pbr_asset_id,
        render_scene_id=scene_id,
        image_url=f"https://cdn.test/pbr-{suffix}.png",
        width=1024,
        height=1024,
        status="candidate",
        variant="pbr_base",
    )
    db.add_all(
        [snapshot, scene, ai_attempt, ai_asset, pbr_render, pbr_quality, pbr_asset]
    )
    db.commit()
    return {
        "render_scene_id": scene_id,
        "snapshot_id": snapshot_id,
        "snapshot_hash": snapshot_hash,
        "room_type": room_type,
        "ai_attempt_id": f"att-ai-{suffix}",
        "ai_asset_id": f"asset-ai-{suffix}",
        "pbr_render_attempt_id": f"att-pbr-{suffix}",
        "pbr_quality_attempt_id": f"att-q-{suffix}",
        "pbr_asset_id": pbr_asset_id,
        "quality_report": report,
        "package_hash": package_hash,
        "renderer_hash": renderer_hash,
    }


@pytest.fixture
def chain(db_session: Session) -> dict:
    user = db_models.User(id="user-1", openid="openid-1")
    style = db_models.StyleTemplate(
        id="style-1", code="modern", name="现代", description="desc"
    )
    plan = db_models.FloorPlanSnapshot(
        id="fps-1",
        source_plan_id="plan-1",
        city="深圳",
        community_name="测试",
        name="A户型",
        area_square_meters=Decimal("89.0"),
        room_summary="2室1厅",
    )
    structure = db_models.StructureSnapshot(
        id="struct-1", floor_plan_snapshot_id="fps-1", rooms=[{"id": "room-living"}]
    )
    job = db_models.RenderJob(
        id="job-1", tenant_id=TENANT, user_id="user-1", style_template_id="style-1"
    )
    db_session.add_all([user, style, plan, structure, job])
    db_session.commit()
    return {
        "living": _add_scene(
            db_session,
            scene_id="scene-1",
            snapshot_id="snap-1",
            snapshot_hash="a" * 64,
            room_type="living_room",
            suffix="1",
        ),
        "bedroom": _add_scene(
            db_session,
            scene_id="scene-2",
            snapshot_id="snap-2",
            snapshot_hash="b" * 64,
            room_type="bedroom",
            suffix="2",
        ),
    }


@pytest.fixture
def storage() -> FakeStorage:
    return FakeStorage()


@pytest.fixture
def service(db_session: Session, storage: FakeStorage) -> ShadowEvaluationService:
    return ShadowEvaluationService(db_session, storage=storage)


@pytest.fixture
def run(service: ShadowEvaluationService) -> db_models.ShadowEvaluationRun:
    return service.create_run(tenant_id=TENANT, config=frozen_shadow_config())


def _blind_eval(ai_scores=(3, 3), pbr_scores=(4, 4), *, seed=SEED, sealed=True):
    scorers = [
        {"scorer_id": f"scorer-{i}", "ai_score": a, "pbr_score": p}
        for i, (a, p) in enumerate(zip(ai_scores, pbr_scores, strict=True))
    ]
    return {
        "rubric_version": RUBRIC,
        "randomization_seed": seed,
        "sealed": sealed,
        "scorers": scorers,
    }


def _complete_case(
    service, run, scene_info, *, blind_eval=True, ai_scores=(3, 3), pbr_scores=(4, 4)
):
    """走完两臂证据（从 attempt 推导）并置 COMPLETE，可选附结构化双人盲评。"""
    case, _ = service.get_or_create_case(
        run=run, render_scene_id=scene_info["render_scene_id"]
    )
    service.record_ai_evidence(case, attempt_id=scene_info["ai_attempt_id"])
    service.record_pbr_evidence(
        case,
        render_attempt_id=scene_info["pbr_render_attempt_id"],
        quality_attempt_id=scene_info["pbr_quality_attempt_id"],
        asset_id=scene_info["pbr_asset_id"],
        quality_report=scene_info["quality_report"],
    )
    service.transition_case(case, ShadowCaseStatus.READY)
    service.transition_case(case, ShadowCaseStatus.PBR_QUEUED)
    service.transition_case(case, ShadowCaseStatus.PBR_RUNNING)
    if blind_eval:
        case.blind_eval_score_json = _blind_eval(ai_scores, pbr_scores)
        service.db.commit()
    service.transition_case(case, ShadowCaseStatus.COMPLETE)
    return case


def _failed_shadow_case(service, run, scene_info, reason="worker_lost"):
    """制造基础设施失败的 FAILED_SHADOW case（无 PBR 证据，结构/时延 unknown）。"""
    case, _ = service.get_or_create_case(
        run=run, render_scene_id=scene_info["render_scene_id"]
    )
    service.transition_case(case, ShadowCaseStatus.READY)
    service.transition_case(case, ShadowCaseStatus.PBR_QUEUED)
    service.transition_case(case, ShadowCaseStatus.FAILED_SHADOW, terminal_reason=reason)
    return case


def _ready_for_seal(service, run, *, isolation_verified=True):
    """推进到 EVALUATING 并写入隔离/夹具回归的可审计证据引用。"""
    service.transition_run(run, ShadowRunStatus.SAMPLE_FROZEN)
    service.transition_run(run, ShadowRunStatus.EVALUATING)
    if isolation_verified:
        run.isolation_verified = True
        run.isolation_evidence_hash = _hash("isolation-evidence")
    run.fixture_regression_pass_rate = Decimal("1.0")
    run.fixture_regression_report_hash = _hash("fixture-regression-report")
    service.db.commit()


# ---------------------------------------------------------------------------
# 表结构 / partial unique index / 外键
# ---------------------------------------------------------------------------


def test_tables_created(db_session: Session):
    inspector = inspect(db_session.get_bind())
    tables = set(inspector.get_table_names())
    assert "shadow_evaluation_runs" in tables
    assert "shadow_evaluation_cases" in tables


def test_active_run_partial_unique_index_exists(db_session: Session):
    inspector = inspect(db_session.get_bind())
    indexes = {i["name"]: i for i in inspector.get_indexes("shadow_evaluation_runs")}
    assert indexes["uq_shadow_eval_runs_active_tenant_config"]["unique"]


def test_run_has_evidence_hash_columns(db_session: Session):
    inspector = inspect(db_session.get_bind())
    cols = {c["name"] for c in inspector.get_columns("shadow_evaluation_runs")}
    assert "isolation_evidence_hash" in cols
    assert "fixture_regression_report_hash" in cols


# ---------------------------------------------------------------------------
# config 冻结与时间窗格式
# ---------------------------------------------------------------------------


def test_create_run_defaults_to_draft(run):
    assert run.status == ShadowRunStatus.DRAFT.value
    assert run.sample_window_end_at is not None


def test_create_run_rejects_unfrozen_default_config(service):
    from app.domains.shadow.schemas import default_shadow_config

    with pytest.raises(ShadowInputValidationError):
        service.create_run(tenant_id=TENANT, config=default_shadow_config())


def test_assert_frozen_rejects_start_after_end():
    with pytest.raises(ValueError):
        frozen_shadow_config(
            sample_window_start="2026-09-01T00:00:00+00:00",
            sample_window_end="2026-08-01T00:00:00+00:00",
        )


def test_create_run_rejects_invalid_window(service):
    cfg = frozen_shadow_config()
    cfg.eligibility.sample_window_end = "also-not-a-date"
    with pytest.raises(ShadowInputValidationError):
        service.create_run(tenant_id=TENANT, config=cfg)


def test_create_run_rejects_duplicate_active(service, run):
    with pytest.raises(ShadowRunActiveExistsError):
        service.create_run(tenant_id=TENANT, config=frozen_shadow_config())


# ---------------------------------------------------------------------------
# run 状态机（封存仅限 EVALUATING）
# ---------------------------------------------------------------------------


def test_transition_run_cannot_seal_directly(service, run):
    _ready_for_seal(service, run)
    with pytest.raises(ShadowRunTransitionError):
        service.transition_run(run, ShadowRunStatus.SEALED)


def test_run_self_transition_is_noop(service, run):
    service.transition_run(run, ShadowRunStatus.SAMPLE_FROZEN)
    before = run.started_at
    service.transition_run(run, ShadowRunStatus.SAMPLE_FROZEN)
    assert run.started_at == before


# ---------------------------------------------------------------------------
# case 同源与租户隔离
# ---------------------------------------------------------------------------


def test_get_or_create_case_derives_same_source(chain, service, run):
    case, created = service.get_or_create_case(
        run=run, render_scene_id=chain["living"]["render_scene_id"]
    )
    assert created is True
    assert case.snapshot_hash == chain["living"]["snapshot_hash"]
    assert case.room_type == "living_room"


def test_case_rejects_cross_tenant_scene(db_session, service, run):
    other_job = db_models.RenderJob(
        id="job-other", tenant_id="tenant-evil", user_id="user-1", style_template_id="style-1"
    )
    other_snap = db_models.SceneSpecSnapshot(
        id="snap-other",
        tenant_id="tenant-evil",
        structure_snapshot_id="struct-1",
        target_room_id="room-living",
        schema_version=1,
        canonical_rules_version="scene-defaults-v1",
        content_hash="c" * 64,
        canonical_json="{}",
        revision=0,
    )
    other_scene = db_models.RenderScene(
        id="scene-evil",
        render_job_id="job-other",
        room_type="living_room",
        scene_spec_snapshot_id="snap-other",
        status="SUCCEEDED",
    )
    db_session.add_all([other_job, other_snap, other_scene])
    db_session.commit()
    with pytest.raises(ShadowInputValidationError):
        service.get_or_create_case(run=run, render_scene_id="scene-evil")


def test_case_rejects_cross_tenant_snapshot_on_same_job(db_session, service, run):
    bad_snapshot = db_models.SceneSpecSnapshot(
        id="snap-mismatch",
        tenant_id="tenant-evil",
        structure_snapshot_id="struct-1",
        target_room_id="room-living",
        schema_version=1,
        canonical_rules_version="scene-defaults-v1",
        content_hash="d" * 64,
        canonical_json="{}",
        revision=0,
    )
    bad_scene = db_models.RenderScene(
        id="scene-snapshot-evil",
        render_job_id="job-1",
        room_type="living_room",
        scene_spec_snapshot_id="snap-mismatch",
        status="SUCCEEDED",
    )
    db_session.add_all([bad_snapshot, bad_scene])
    db_session.commit()
    with pytest.raises(ShadowInputValidationError):
        service.get_or_create_case(run=run, render_scene_id="scene-snapshot-evil")


# ---------------------------------------------------------------------------
# case 状态机、终态证据/原因、自环 no-op
# ---------------------------------------------------------------------------


def test_case_happy_path(service, run, chain):
    case = _complete_case(service, run, chain["living"])
    assert case.status == ShadowCaseStatus.COMPLETE.value


def test_complete_requires_both_arms(service, run, chain):
    case, _ = service.get_or_create_case(
        run=run, render_scene_id=chain["living"]["render_scene_id"]
    )
    service.transition_case(case, ShadowCaseStatus.READY)
    service.transition_case(case, ShadowCaseStatus.PBR_QUEUED)
    service.transition_case(case, ShadowCaseStatus.PBR_RUNNING)
    with pytest.raises(ShadowCaseTransitionError):
        service.transition_case(case, ShadowCaseStatus.COMPLETE)


def test_ineligible_requires_reason(service, run, chain):
    case, _ = service.get_or_create_case(
        run=run, render_scene_id=chain["living"]["render_scene_id"]
    )
    with pytest.raises(ShadowCaseTransitionError):
        service.transition_case(case, ShadowCaseStatus.INELIGIBLE)


def test_terminal_self_transition_noop(service, run, chain):
    case = _complete_case(service, run, chain["living"])
    before = case.terminal_at
    service.transition_case(case, ShadowCaseStatus.COMPLETE)
    assert case.terminal_at == before


def test_sealed_run_rejects_case_self_loop(service, run, chain):
    case = _complete_case(service, run, chain["living"])
    _ready_for_seal(service, run)
    service.seal_run(run)
    with pytest.raises(ShadowRunSealedError):
        service.transition_case(case, ShadowCaseStatus.COMPLETE)


# ---------------------------------------------------------------------------
# evidence 从权威 attempt 推导（AI 需可读资产）
# ---------------------------------------------------------------------------


def test_ai_evidence_derived(service, run, chain):
    case, _ = service.get_or_create_case(
        run=run, render_scene_id=chain["living"]["render_scene_id"]
    )
    service.record_ai_evidence(case, attempt_id=chain["living"]["ai_attempt_id"])
    assert case.ai_success is True
    assert case.ai_duration_ms == 12000
    assert case.ai_cost == Decimal("1.5")
    assert case.ai_asset_id == chain["living"]["ai_asset_id"]


def test_ai_success_false_without_asset(db_session, service, run, chain):
    no_asset = db_models.RenderAttempt(
        id="att-ai-noasset",
        render_scene_id="scene-1",
        attempt_type="generation",
        attempt_no=5,
        status="SUCCEEDED",
        duration_ms=5000,
        asset_id=None,
    )
    db_session.add(no_asset)
    db_session.commit()
    case, _ = service.get_or_create_case(
        run=run, render_scene_id=chain["living"]["render_scene_id"]
    )
    service.record_ai_evidence(case, attempt_id="att-ai-noasset")
    assert case.ai_success is False


def test_ai_evidence_rejects_pending_attempt(db_session, service, run, chain):
    pending_attempt = db_models.RenderAttempt(
        id="att-ai-pending",
        render_scene_id="scene-1",
        attempt_type="generation",
        attempt_no=6,
        status="PENDING",
        duration_ms=5000,
        asset_id=None,
    )
    db_session.add(pending_attempt)
    db_session.commit()
    case, _ = service.get_or_create_case(
        run=run, render_scene_id=chain["living"]["render_scene_id"]
    )
    with pytest.raises(ShadowInputValidationError):
        service.record_ai_evidence(case, attempt_id="att-ai-pending")


def test_pbr_evidence_rejects_non_terminal_quality_attempt(
    db_session, service, run, chain
):
    quality_attempt = db_session.get(
        db_models.RenderAttempt, chain["living"]["pbr_quality_attempt_id"]
    )
    assert quality_attempt is not None
    quality_attempt.status = "QUEUED"
    db_session.commit()
    case, _ = service.get_or_create_case(
        run=run, render_scene_id=chain["living"]["render_scene_id"]
    )
    with pytest.raises(ShadowInputValidationError):
        service.record_pbr_evidence(
            case,
            render_attempt_id=chain["living"]["pbr_render_attempt_id"],
            quality_attempt_id=chain["living"]["pbr_quality_attempt_id"],
            asset_id=chain["living"]["pbr_asset_id"],
            quality_report=chain["living"]["quality_report"],
        )


# ---------------------------------------------------------------------------
# PBR 同源链闭合（#2）
# ---------------------------------------------------------------------------


def test_pbr_evidence_derived_and_bound(service, run, chain):
    case, _ = service.get_or_create_case(
        run=run, render_scene_id=chain["living"]["render_scene_id"]
    )
    service.record_pbr_evidence(
        case,
        render_attempt_id=chain["living"]["pbr_render_attempt_id"],
        quality_attempt_id=chain["living"]["pbr_quality_attempt_id"],
        asset_id=chain["living"]["pbr_asset_id"],
        quality_report=chain["living"]["quality_report"],
    )
    assert case.pbr_success is True
    assert case.pbr_structure_passed is True
    assert case.pbr_quality_report_hash == chain["living"]["quality_report"].content_hash()
    assert case.pbr_cost == Decimal("0.900000")


def test_pbr_failure_evidence_derives_metrics_from_terminal_attempts(
    db_session, service, run, chain
):
    case, _ = service.get_or_create_case(
        run=run, render_scene_id=chain["living"]["render_scene_id"]
    )
    quality_attempt = db_session.get(
        db_models.RenderAttempt, chain["living"]["pbr_quality_attempt_id"]
    )
    assert quality_attempt is not None
    quality_attempt.status = "FAILED"
    quality_attempt.error_code = "quality_gate_failed"
    db_session.commit()

    recorded = service.record_pbr_failure_evidence(
        case,
        terminal_reason="quality_gate_failed",
        render_attempt_id=chain["living"]["pbr_render_attempt_id"],
        quality_attempt_id=quality_attempt.id,
        evidence={"source": "test"},
    )

    assert recorded.pbr_success is False
    assert recorded.pbr_render_attempt_id == chain["living"]["pbr_render_attempt_id"]
    assert recorded.pbr_quality_attempt_id == quality_attempt.id
    assert recorded.pbr_duration_ms == 45000
    assert recorded.pbr_cost_unknown is False
    assert recorded.pbr_evidence_json == {
        "terminal_reason": "quality_gate_failed",
        "source": "test",
    }


def test_reconciliation_is_order_independent_and_completes_after_both_arms(
    db_session, service, storage, run, chain
):
    scene_info = chain["living"]
    asset = db_session.get(db_models.RenderAsset, scene_info["pbr_asset_id"])
    assert asset is not None
    report_path = "shadow-test/quality-report.json"
    asset.provenance_manifest_json = {"quality_report_object_path": report_path}
    storage.objects[report_path] = scene_info["quality_report"].canonical_json().encode()
    db_session.commit()
    case, _ = service.get_or_create_case(
        run=run, render_scene_id=scene_info["render_scene_id"]
    )
    service.transition_case(case, ShadowCaseStatus.READY)
    service.transition_case(case, ShadowCaseStatus.PBR_QUEUED)
    service.transition_case(case, ShadowCaseStatus.PBR_RUNNING)

    reconciler = ShadowEvidenceReconciler(db_session, storage)
    first = reconciler.reconcile_case(case.id, pbr_asset_id=asset.id)
    second = reconciler.reconcile_case(case.id)

    assert first.ai_recorded is True
    assert first.pbr_recorded is True
    assert first.status == ShadowCaseStatus.COMPLETE.value
    assert second.ai_recorded is False
    assert second.pbr_recorded is False
    assert second.status == ShadowCaseStatus.COMPLETE.value


def test_reconciliation_waits_for_both_arms_then_preserves_pbr_failure_reason(
    db_session, service, storage, run, chain
):
    scene_info = chain["living"]
    quality_attempt = db_session.get(
        db_models.RenderAttempt, scene_info["pbr_quality_attempt_id"]
    )
    assert quality_attempt is not None
    quality_attempt.status = "FAILED"
    quality_attempt.error_code = "quality_gate_failed"
    db_session.commit()
    case, _ = service.get_or_create_case(
        run=run, render_scene_id=scene_info["render_scene_id"]
    )
    service.transition_case(case, ShadowCaseStatus.READY)
    service.transition_case(case, ShadowCaseStatus.PBR_QUEUED)
    service.transition_case(case, ShadowCaseStatus.PBR_RUNNING)

    result = ShadowEvidenceReconciler(db_session, storage).reconcile_case(case.id)

    assert result.ai_recorded is True
    assert result.pbr_recorded is True
    assert result.status == ShadowCaseStatus.FAILED_SHADOW.value
    assert case.terminal_reason == "quality_gate_failed"


def test_reconciliation_records_old_ai_failure_without_hiding_pbr_evidence(
    db_session, service, storage, run, chain
):
    scene_info = chain["living"]
    pbr_asset = db_session.get(db_models.RenderAsset, scene_info["pbr_asset_id"])
    ai_attempt = db_session.get(db_models.RenderAttempt, scene_info["ai_attempt_id"])
    assert pbr_asset is not None and ai_attempt is not None
    report_path = "shadow-test/ai-failure-quality-report.json"
    pbr_asset.provenance_manifest_json = {"quality_report_object_path": report_path}
    storage.objects[report_path] = scene_info["quality_report"].canonical_json().encode()
    ai_attempt.status = "FAILED"
    ai_attempt.error_code = "provider_failed"
    db_session.commit()
    case, _ = service.get_or_create_case(
        run=run, render_scene_id=scene_info["render_scene_id"]
    )
    service.transition_case(case, ShadowCaseStatus.READY)
    service.transition_case(case, ShadowCaseStatus.PBR_QUEUED)
    service.transition_case(case, ShadowCaseStatus.PBR_RUNNING)

    result = ShadowEvidenceReconciler(db_session, storage).reconcile_case(
        case.id, pbr_asset_id=pbr_asset.id
    )

    assert result.status == ShadowCaseStatus.FAILED_SHADOW.value
    assert case.ai_success is False
    assert case.pbr_success is True
    assert case.terminal_reason == "ai_legacy_failed"


def test_pbr_rejects_report_with_wrong_snapshot(service, run, chain):
    # 报告 snapshot 身份与 case 不一致（跨场景拼接）→ 拒绝。
    foreign_report = _pbr_report(
        "snap-2", "b" * 64,
        chain["living"]["package_hash"], chain["living"]["renderer_hash"],
        _hash("bundle-x"), "PASS",
    )
    case, _ = service.get_or_create_case(
        run=run, render_scene_id=chain["living"]["render_scene_id"]
    )
    with pytest.raises(ShadowInputValidationError):
        service.record_pbr_evidence(
            case,
            render_attempt_id=chain["living"]["pbr_render_attempt_id"],
            quality_attempt_id=chain["living"]["pbr_quality_attempt_id"],
            asset_id=chain["living"]["pbr_asset_id"],
            quality_report=foreign_report,
        )


def test_pbr_rejects_cross_scene_asset(service, run, chain):
    # asset 属于 scene-2，不能用于 scene-1 的 case。
    case, _ = service.get_or_create_case(
        run=run, render_scene_id=chain["living"]["render_scene_id"]
    )
    with pytest.raises(ShadowInputValidationError):
        service.record_pbr_evidence(
            case,
            render_attempt_id=chain["living"]["pbr_render_attempt_id"],
            quality_attempt_id=chain["living"]["pbr_quality_attempt_id"],
            asset_id=chain["bedroom"]["pbr_asset_id"],
            quality_report=chain["living"]["quality_report"],
        )


def test_pbr_rejects_attempt_asset_mismatch(db_session, service, run, chain):
    # render attempt 的 asset_id 与传入 asset 不一致 → 拒绝。
    case, _ = service.get_or_create_case(
        run=run, render_scene_id=chain["living"]["render_scene_id"]
    )
    # 用 scene-1 的 report 但传 scene-1 另一个 candidate 资产（attempt.asset_id 不符）
    extra_asset = db_models.RenderAsset(
        id="asset-pbr-extra",
        render_scene_id="scene-1",
        image_url="https://cdn.test/extra.png",
        width=1024,
        height=1024,
        status="candidate",
        variant="pbr_base",
    )
    db_session.add(extra_asset)
    db_session.commit()
    with pytest.raises(ShadowInputValidationError):
        service.record_pbr_evidence(
            case,
            render_attempt_id=chain["living"]["pbr_render_attempt_id"],
            quality_attempt_id=chain["living"]["pbr_quality_attempt_id"],
            asset_id="asset-pbr-extra",
            quality_report=chain["living"]["quality_report"],
        )


def test_pbr_rejects_bundle_manifest_mismatch(db_session, service, run, chain):
    case, _ = service.get_or_create_case(
        run=run, render_scene_id=chain["living"]["render_scene_id"]
    )
    report = chain["living"]["quality_report"].model_copy(
        update={"bundle_manifest_hash": _hash("other-bundle")}
    )
    quality_attempt = db_session.get(
        db_models.RenderAttempt, chain["living"]["pbr_quality_attempt_id"]
    )
    assert quality_attempt is not None
    quality_attempt.output_manifest_hash = report.content_hash()
    db_session.commit()
    with pytest.raises(ShadowInputValidationError):
        service.record_pbr_evidence(
            case,
            render_attempt_id=chain["living"]["pbr_render_attempt_id"],
            quality_attempt_id=chain["living"]["pbr_quality_attempt_id"],
            asset_id=chain["living"]["pbr_asset_id"],
            quality_report=report,
        )


def test_pbr_fail_report_not_success(db_session, service, run, chain):
    scene = _add_scene(
        db_session,
        scene_id="scene-fail",
        snapshot_id="snap-fail",
        snapshot_hash="f" * 64,
        room_type="living_room",
        suffix="fail",
        pbr_result="FAIL",
    )
    case, _ = service.get_or_create_case(run=run, render_scene_id=scene["render_scene_id"])
    service.record_pbr_evidence(
        case,
        render_attempt_id=scene["pbr_render_attempt_id"],
        quality_attempt_id=scene["pbr_quality_attempt_id"],
        asset_id=scene["pbr_asset_id"],
        quality_report=scene["quality_report"],
    )
    assert case.pbr_structure_passed is False
    assert case.pbr_success is False


# ---------------------------------------------------------------------------
# 盲评结构化（#5）
# ---------------------------------------------------------------------------


def test_blind_eval_rejects_duplicate_scorer(service, run, chain):
    case = _complete_case(service, run, chain["living"], blind_eval=False)
    case.blind_eval_score_json = {
        "rubric_version": RUBRIC,
        "randomization_seed": SEED,
        "sealed": True,
        "scorers": [
            {"scorer_id": "s1", "ai_score": 3, "pbr_score": 4},
            {"scorer_id": "s1", "ai_score": 3, "pbr_score": 4},  # 重复
        ],
    }
    service.db.commit()
    _ready_for_seal(service, run)
    with pytest.raises(ShadowRunNotReadyError):
        service.seal_run(run)


def test_blind_eval_rejects_unsealed(service, run, chain):
    case = _complete_case(service, run, chain["living"], blind_eval=False)
    case.blind_eval_score_json = _blind_eval(sealed=False)
    service.db.commit()
    _ready_for_seal(service, run)
    with pytest.raises(ShadowRunNotReadyError):
        service.seal_run(run)


def test_blind_eval_rejects_wrong_seed(service, run, chain):
    case = _complete_case(service, run, chain["living"], blind_eval=False)
    case.blind_eval_score_json = _blind_eval(seed=999)
    service.db.commit()
    _ready_for_seal(service, run)
    with pytest.raises(ShadowRunNotReadyError):
        service.seal_run(run)


def test_blind_eval_rejects_single_scorer(service, run, chain):
    case = _complete_case(service, run, chain["living"], blind_eval=False)
    case.blind_eval_score_json = _blind_eval(ai_scores=(3,), pbr_scores=(4,))
    service.db.commit()
    _ready_for_seal(service, run)
    with pytest.raises(ShadowRunNotReadyError):
        service.seal_run(run)


def test_blind_eval_rejects_extra_sensitive_fields(service, run, chain):
    case = _complete_case(service, run, chain["living"], blind_eval=False)
    score = _blind_eval()
    score["signed_url"] = "https://private.example/report?signature=secret"
    score["scorers"][0]["phone"] = "13800138000"
    case.blind_eval_score_json = score
    service.db.commit()
    _ready_for_seal(service, run)
    with pytest.raises(ShadowRunNotReadyError):
        service.seal_run(run)


# ---------------------------------------------------------------------------
# 结构/时延缺失证据（#3/#4，聚合层）
# ---------------------------------------------------------------------------


def test_aggregate_structure_unknown_is_not_failure(service, run, chain):
    # 1 COMPLETE（结构 True）+ 1 FAILED_SHADOW（结构 None）→ 结构率为 None（EXTEND），非 0。
    _complete_case(service, run, chain["living"])
    _failed_shadow_case(service, run, chain["bedroom"])
    config = ShadowEvaluationConfigV1.model_validate(run.config_json)
    metrics = aggregate_run_metrics(service.db, run, config)
    assert metrics.structure_hard_pass_rate is None


def test_aggregate_structure_explicit_fail(service, run, chain, db_session):
    scene = _add_scene(
        db_session,
        scene_id="scene-sf",
        snapshot_id="snap-sf",
        snapshot_hash="9" * 64,
        room_type="living_room",
        suffix="sf",
        pbr_result="FAIL",
    )
    _complete_case(service, run, scene)  # COMPLETE 但结构 FAIL
    config = ShadowEvaluationConfigV1.model_validate(run.config_json)
    metrics = aggregate_run_metrics(service.db, run, config)
    assert metrics.structure_hard_pass_rate == 0.0


def test_aggregate_latency_unknown_count(service, run, chain):
    _complete_case(service, run, chain["living"])
    _failed_shadow_case(service, run, chain["bedroom"])  # 时长缺失
    config = ShadowEvaluationConfigV1.model_validate(run.config_json)
    metrics = aggregate_run_metrics(service.db, run, config)
    assert metrics.latency_unknown_count == 1


# ---------------------------------------------------------------------------
# seal_run 从证据复算决策 + 写入对象存储（#1/#3/#6）
# ---------------------------------------------------------------------------


def _go_config():
    cfg = frozen_shadow_config()
    cfg.thresholds.min_sample_total = 2
    cfg.thresholds.min_sample_per_room_type = 1
    return cfg


def _make_go_run(service, db_session):
    run = service.create_run(tenant_id=TENANT, config=_go_config())
    living = _add_scene(
        db_session,
        scene_id="scene-go-l",
        snapshot_id="snap-go-l",
        snapshot_hash="1" * 64,
        room_type="living_room",
        suffix="gol",
        ai_duration_ms=40000,
        pbr_duration_ms=45000,
    )
    bedroom = _add_scene(
        db_session,
        scene_id="scene-go-b",
        snapshot_id="snap-go-b",
        snapshot_hash="2" * 64,
        room_type="bedroom",
        suffix="gob",
        ai_duration_ms=40000,
        pbr_duration_ms=45000,
    )
    _complete_case(service, run, living)
    _complete_case(service, run, bedroom)
    return run


def test_seal_derives_go_and_writes_report(service, storage, db_session, chain):
    run = _make_go_run(service, db_session)
    _ready_for_seal(service, run)
    service.seal_run(run)
    assert run.status == ShadowRunStatus.SEALED.value
    assert run.decision == ShadowEvaluationDecision.GO.value
    assert run.decision_reasons_json == []
    # canonical report 真正写入对象存储且可下载、hash 一致。
    assert run.report_object_path in storage.objects
    from app.integrations.scene_renderer.canonical import sha256_hex

    assert sha256_hex(storage.objects[run.report_object_path]) == run.report_hash
    report = json.loads(storage.objects[run.report_object_path])
    assert report["evidence"]["isolation"]["evidence_hash"] == _hash(
        "isolation-evidence"
    )
    assert report["evidence"]["fixture_regression"]["report_hash"] == _hash(
        "fixture-regression-report"
    )


def test_seal_supports_streaming_storage_body(db_session, chain):
    storage = FakeStorage(streaming_body=True)
    service = ShadowEvaluationService(db_session, storage=storage)
    run = _make_go_run(service, db_session)
    _ready_for_seal(service, run)
    service.seal_run(run)
    assert run.status == ShadowRunStatus.SEALED.value


def test_seal_storage_failure_does_not_seal(db_session, chain):
    failing_storage = FakeStorage(fail_put=True)
    service = ShadowEvaluationService(db_session, storage=failing_storage)
    run = _make_go_run(service, db_session)
    _ready_for_seal(service, run)
    with pytest.raises(ShadowRunNotReadyError):
        service.seal_run(run)
    assert run.status == ShadowRunStatus.EVALUATING.value  # 未封存


def test_seal_requires_storage(db_session, chain):
    service = ShadowEvaluationService(db_session, storage=None)
    run = service.create_run(tenant_id=TENANT, config=frozen_shadow_config())
    _complete_case(service, run, chain["living"])
    _ready_for_seal(service, run)
    with pytest.raises(ShadowRunNotReadyError):
        service.seal_run(run)


def test_seal_derives_extend_insufficient_sample(service, run, chain):
    _complete_case(service, run, chain["living"])
    _ready_for_seal(service, run)
    service.seal_run(run)
    assert run.decision == ShadowEvaluationDecision.EXTEND.value
    assert "insufficient_total_sample" in run.decision_reasons_json


def test_seal_structure_fail_is_no_go(service, db_session, chain):
    cfg = _go_config()
    run = service.create_run(tenant_id=TENANT, config=cfg)
    scene = _add_scene(
        db_session,
        scene_id="scene-ng",
        snapshot_id="snap-ng",
        snapshot_hash="8" * 64,
        room_type="living_room",
        suffix="ng",
        pbr_result="FAIL",
    )
    _complete_case(service, run, scene)  # 结构明确 FAIL
    _ready_for_seal(service, run)
    service.seal_run(run)
    assert run.decision == ShadowEvaluationDecision.NO_GO.value
    assert "structure_hard_pass_below_min" in run.decision_reasons_json


def test_seal_structure_unknown_is_extend_not_no_go(service, run, chain):
    # 结构 unknown（FAILED_SHADOW）→ EXTEND，不得 NO_GO。
    _complete_case(service, run, chain["living"])
    _failed_shadow_case(service, run, chain["bedroom"])
    _ready_for_seal(service, run)
    service.seal_run(run)
    assert run.decision == ShadowEvaluationDecision.EXTEND.value
    assert "structure_hard_pass_below_min" not in run.decision_reasons_json


def test_seal_all_ineligible_cannot_be_go(service, run, chain):
    case, _ = service.get_or_create_case(
        run=run, render_scene_id=chain["living"]["render_scene_id"]
    )
    service.transition_case(
        case, ShadowCaseStatus.INELIGIBLE, ineligible_reason="asset_missing"
    )
    _ready_for_seal(service, run)
    service.seal_run(run)
    assert run.decision != ShadowEvaluationDecision.GO.value


def test_seal_isolation_violation_is_no_go(service, db_session, chain):
    run = _make_go_run(service, db_session)
    _ready_for_seal(service, run)
    run.isolation_violated = True
    service.db.commit()
    service.seal_run(run)
    assert run.decision == ShadowEvaluationDecision.NO_GO.value
    assert "isolation_violated" in run.decision_reasons_json


def test_seal_requires_evaluating(service, run, chain):
    _complete_case(service, run, chain["living"])
    service.transition_run(run, ShadowRunStatus.SAMPLE_FROZEN)
    run.isolation_verified = True
    run.isolation_evidence_hash = _hash("iso")
    run.fixture_regression_pass_rate = Decimal("1.0")
    run.fixture_regression_report_hash = _hash("fix")
    service.db.commit()
    with pytest.raises(ShadowRunTransitionError):
        service.seal_run(run)


def test_seal_requires_isolation_evidence_hash(service, run, chain):
    _complete_case(service, run, chain["living"])
    _ready_for_seal(service, run)
    run.isolation_evidence_hash = None  # 移除证据引用
    service.db.commit()
    with pytest.raises(ShadowRunNotReadyError):
        service.seal_run(run)


def test_seal_requires_fixture_regression_evidence(service, run, chain):
    _complete_case(service, run, chain["living"])
    _ready_for_seal(service, run)
    run.fixture_regression_report_hash = None
    service.db.commit()
    with pytest.raises(ShadowRunNotReadyError):
        service.seal_run(run)


@pytest.mark.parametrize("field", ["isolation_evidence_hash", "fixture_regression_report_hash"])
def test_seal_rejects_non_sha256_evidence_hash(service, run, chain, field):
    _complete_case(service, run, chain["living"])
    _ready_for_seal(service, run)
    setattr(run, field, "not-a-sha256")
    service.db.commit()
    with pytest.raises(ShadowRunNotReadyError):
        service.seal_run(run)


def test_seal_requires_cases(service, run):
    _ready_for_seal(service, run)
    with pytest.raises(ShadowRunNotReadyError):
        service.seal_run(run)


def test_reseal_rejected(service, db_session, chain):
    run = _make_go_run(service, db_session)
    _ready_for_seal(service, run)
    service.seal_run(run)
    before = run.report_hash
    with pytest.raises(ShadowRunSealedError):
        service.seal_run(run)
    assert run.report_hash == before
