from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session, sessionmaker

from app.core.storage import StorageObject
from app.core.tenancy import DEFAULT_TENANT_ID
from app.db import models as db_models
from app.db.base import Base
from app.domains.floorplans.service import FloorPlanService
from app.domains.quotas.service import QuotaService
from app.domains.rendering.pipeline import RenderPipeline
from app.domains.rendering.quality import QualityCheckError, QualityIssue
from app.domains.rendering.schemas import RenderJobStatus, RenderSceneStatus
from app.domains.rendering.service import (
    RenderJobService,
    _render_asset_url_expires_seconds,
)
from app.integrations.ai_render.base import AiRenderError, AiRenderRequest, AiRenderResult
from app.integrations.kujiale.cache import KujialeCache
from app.integrations.kujiale.mock import MockKujialeAdapter
from tests.helpers.rendering import freeze_scene_for_test

MODEL_SNAPSHOT = {
    "protocol": "ali_multimodal",
    "model": "wan2.7-image-pro",
    "params": {"quality": "low", "unit_price": {"per_image": 0.04}},
    "unit_price": {"per_image": 0.04},
}


class RecordingStorage:
    def __init__(self) -> None:
        self.paths: list[str] = []

    def put_bytes(
        self,
        path: str,
        content_type: str,
        data: bytes,
        *,
        public_read: bool = False,
    ) -> StorageObject:
        self.paths.append(path)
        return StorageObject(
            path=path,
            url=f"https://assets.test/{path}",
            content_type=content_type,
            size_bytes=len(data),
        )

    def signed_url(self, path: str, expires_seconds: int) -> str:
        # 公网签名 URL(A8 控制图投递);#2:model_input 图签名失败 → 场景显式失败
        return f"https://assets.test/{path}?expires={expires_seconds}"


class SuccessRenderer:
    protocol = "ali_multimodal"  # A8 preflight:放行 whitebox+semantic 双图 bundle

    def __init__(self, usage: dict | None = None, seed: int | None = None) -> None:
        self.usage = usage
        self.seed = seed

    def render_scene(self, request: AiRenderRequest) -> AiRenderResult:
        return AiRenderResult(
            image_url="provider://image/1",
            image_bytes=b"image-bytes",
            mime_type="image/png",
            width=8,
            height=8,
            provider_request_id="prov-req-1",
            usage_json=self.usage,
            seed=self.seed,
        )


class FailingRenderer:
    protocol = "ali_multimodal"

    def render_scene(self, request: AiRenderRequest) -> AiRenderResult:
        raise AiRenderError("provider unavailable")


class RejectAssetChecker:
    """质检在 check_asset(store 之后)拒绝——图已上传。"""

    def check_render_result(self, scene_id: str, result: AiRenderResult) -> None:
        return None

    def check_asset(self, scene_id: str, image_url: str, width: int, height: int) -> None:
        raise QualityCheckError([QualityIssue(scene_id=scene_id, code="too_small", message="x")])

    def check_job(self, job: db_models.RenderJob) -> None:
        return None


class RejectResultChecker:
    """质检在 check_render_result(store 之前)拒绝——图未上传。"""

    def check_render_result(self, scene_id: str, result: AiRenderResult) -> None:
        raise QualityCheckError([QualityIssue(scene_id=scene_id, code="bad", message="x")])

    def check_asset(self, scene_id: str, image_url: str, width: int, height: int) -> None:
        return None

    def check_job(self, job: db_models.RenderJob) -> None:
        return None


@pytest.fixture
def db_session() -> Session:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    session = session_factory()
    try:
        yield session
    finally:
        session.close()


def _valid_room_contour() -> dict:
    # 4m x 4m 方形房(16 m²),经 SpatialModelBuilder 解析出有效多边形,过结构语义闸(OPT1-14)
    corners = [(0, 0), (4000, 0), (4000, 4000), (0, 4000), (0, 0)]
    return {
        "curves": [
            {"tp": "LS2", "p0": {"x": a[0], "y": a[1]}, "p1": {"x": b[0], "y": b[1]}}
            for a, b in zip(corners, corners[1:], strict=False)
        ]
    }


def _make_job_with_scene(
    db_session: Session,
    *,
    furniture_control_style: str = "semantic_footprint_v1",
) -> tuple[str, str]:
    style = db_models.StyleTemplate(
        id="style-x",
        code="modern_minimal",
        name="现代简约",
        description="d",
        enabled=True,
        prompt_config={},
    )
    floorplan = db_models.FloorPlanSnapshot(
        id="fp-attempt-1",
        source_plan_id="plan-attempt",
        city="深圳",
        community_name="c",
        name="n",
        area_square_meters=16,
        room_summary="1室",
    )
    structure = db_models.StructureSnapshot(
        id="struct-attempt-1",
        floor_plan_snapshot_id=floorplan.id,
        rooms=[
            {
                "roomId": "room-1",
                "name": "客厅",
                "roomType": "living_room",
                "area": 16.0,
                "roomContour": _valid_room_contour(),
            }
        ],
        walls=[],
        openings=[],
        element_mesh_summary=[],
    )
    job = db_models.RenderJob(
        id="job-attempt-1",
        tenant_id=DEFAULT_TENANT_ID,
        user_id="user-x",
        floor_plan_snapshot_id=floorplan.id,
        structure_snapshot_id=structure.id,
        style_template_id=style.id,
        status=RenderJobStatus.QUEUED.value,
    )
    scene = db_models.RenderScene(
        id="scene-attempt-1",
        render_job_id=job.id,
        room_type="客厅",
        structure_room_id="room-1",
        status=RenderSceneStatus.PENDING.value,
    )
    user = db_models.User(id="user-x", openid="openid-x")
    db_session.add_all([user, style, floorplan, structure, job, scene])
    db_session.commit()
    freeze_scene_for_test(
        db_session,
        job,
        scene,
        camera_xy=None,
        furniture_control_style=furniture_control_style,
        render_mode="edit",
        model_snapshot=MODEL_SNAPSHOT,
    )
    return job.id, scene.id


def test_successful_render_records_succeeded_attempt(db_session: Session) -> None:
    job_id, scene_id = _make_job_with_scene(db_session)
    RenderPipeline(
        db_session=db_session,
        renderer=SuccessRenderer(usage={"total_tokens": 1290}, seed=42),
        storage=RecordingStorage(),
        model_snapshot=MODEL_SNAPSHOT,
    ).run(job_id)

    attempt = db_session.scalar(select(db_models.RenderAttempt))
    assert attempt is not None
    assert attempt.attempt_type == "generation"
    assert attempt.attempt_no == 1
    assert attempt.status == "SUCCEEDED"
    assert attempt.model_protocol == "ali_multimodal"
    assert attempt.model_name == "wan2.7-image-pro"
    assert attempt.model_params_json == MODEL_SNAPSHOT["params"]
    assert attempt.unit_price_snapshot_json == {"per_image": 0.04}
    assert attempt.prompt
    assert attempt.provider_request_id == "prov-req-1"
    assert attempt.usage_json == {"total_tokens": 1290}
    assert attempt.seed == 42
    assert attempt.asset_id is not None
    assert attempt.started_at is not None
    assert attempt.finished_at is not None
    assert attempt.duration_ms is not None and attempt.duration_ms >= 0


def test_successful_render_marks_asset_selected_and_sets_pointer(db_session: Session) -> None:
    job_id, scene_id = _make_job_with_scene(db_session)
    storage = RecordingStorage()
    RenderPipeline(
        db_session=db_session,
        renderer=SuccessRenderer(),
        storage=storage,
        model_snapshot=MODEL_SNAPSHOT,
    ).run(job_id)

    asset = db_session.scalar(select(db_models.RenderAsset))
    scene = db_session.get(db_models.RenderScene, scene_id)
    attempt = db_session.scalar(select(db_models.RenderAttempt))
    assert asset is not None
    assert asset.status == "selected"
    assert scene is not None
    assert scene.selected_asset_id == asset.id
    assert attempt is not None
    assert attempt.asset_id == asset.id
    # 存储路径含 attempt 维度
    assert f"render-jobs/{job_id}/scenes/{scene_id}/1.png" in storage.paths


def test_render_error_records_failed_attempt_without_asset(db_session: Session) -> None:
    job_id, scene_id = _make_job_with_scene(db_session)
    RenderPipeline(
        db_session=db_session,
        renderer=FailingRenderer(),
        storage=RecordingStorage(),
        model_snapshot=MODEL_SNAPSHOT,
    ).run(job_id)

    attempt = db_session.scalar(select(db_models.RenderAttempt))
    asset_count = db_session.scalar(select(func.count()).select_from(db_models.RenderAsset))
    scene = db_session.get(db_models.RenderScene, scene_id)
    assert attempt is not None
    assert attempt.status == "FAILED"
    assert attempt.error_code == "AiRenderError"
    assert attempt.asset_id is None
    assert asset_count == 0
    assert scene is not None
    assert scene.status == RenderSceneStatus.FAILED.value
    assert scene.selected_asset_id is None


def test_retry_increments_attempt_no(db_session: Session) -> None:
    job_id, scene_id = _make_job_with_scene(db_session)
    RenderPipeline(
        db_session=db_session,
        renderer=FailingRenderer(),
        storage=RecordingStorage(),
        model_snapshot=MODEL_SNAPSHOT,
    ).run(job_id)

    # 手动重置为 PENDING(模拟 retry_failed_scene 效果)后再跑一轮
    scene = db_session.get(db_models.RenderScene, scene_id)
    scene.status = RenderSceneStatus.PENDING.value
    db_session.get(db_models.RenderJob, job_id).status = RenderJobStatus.QUEUED.value
    db_session.commit()

    RenderPipeline(
        db_session=db_session,
        renderer=SuccessRenderer(),
        storage=RecordingStorage(),
        model_snapshot=MODEL_SNAPSHOT,
    ).run(job_id)

    attempts = db_session.scalars(
        select(db_models.RenderAttempt).order_by(db_models.RenderAttempt.attempt_no)
    ).all()
    assert [a.attempt_no for a in attempts] == [1, 2]
    assert [a.status for a in attempts] == ["FAILED", "SUCCEEDED"]


def test_quality_rejection_after_store_records_rejected_asset(db_session: Session) -> None:
    job_id, scene_id = _make_job_with_scene(db_session)
    RenderPipeline(
        db_session=db_session,
        renderer=SuccessRenderer(),
        storage=RecordingStorage(),
        quality_checker=RejectAssetChecker(),
        model_snapshot=MODEL_SNAPSHOT,
    ).run(job_id)

    attempt = db_session.scalar(select(db_models.RenderAttempt))
    asset = db_session.scalar(select(db_models.RenderAsset))
    scene = db_session.get(db_models.RenderScene, scene_id)
    assert attempt is not None
    assert attempt.status == "QUALITY_REJECTED"
    # 图已上传 → 落 rejected 候选资产(而非孤儿对象)
    assert asset is not None
    assert asset.status == "rejected"
    assert attempt.asset_id == asset.id
    assert scene is not None
    assert scene.status == RenderSceneStatus.FAILED.value
    assert scene.selected_asset_id is None


def test_quality_rejection_before_store_records_no_asset(db_session: Session) -> None:
    job_id, scene_id = _make_job_with_scene(db_session)
    RenderPipeline(
        db_session=db_session,
        renderer=SuccessRenderer(),
        storage=RecordingStorage(),
        quality_checker=RejectResultChecker(),
        model_snapshot=MODEL_SNAPSHOT,
    ).run(job_id)

    attempt = db_session.scalar(select(db_models.RenderAttempt))
    asset_count = db_session.scalar(select(func.count()).select_from(db_models.RenderAsset))
    assert attempt is not None
    assert attempt.status == "QUALITY_REJECTED"
    assert attempt.asset_id is None
    assert asset_count == 0


def test_reclaim_interrupts_running_attempt(db_session: Session) -> None:
    job_id, scene_id = _make_job_with_scene(db_session)
    now = datetime.now(UTC)
    scene = db_session.get(db_models.RenderScene, scene_id)
    job = db_session.get(db_models.RenderJob, job_id)
    job.status = RenderJobStatus.RENDERING.value
    scene.status = RenderSceneStatus.RENDERING.value
    scene.claim_token = "dead-worker"
    scene.lease_expires_at = now - timedelta(minutes=10)
    db_session.add(
        db_models.RenderAttempt(
            id="att-running",
            render_scene_id=scene_id,
            attempt_type="generation",
            attempt_no=1,
            status="RUNNING",
            started_at=now - timedelta(minutes=15),
        )
    )
    db_session.commit()

    service = RenderJobService(
        db_session=db_session,
        floorplan_service=FloorPlanService(
            db_session=db_session,
            adapter=MockKujialeAdapter(),
            cache=KujialeCache(db_session),
        ),
        quota_service=QuotaService(db_session=db_session, daily_limit=3),
        queue=_NoopQueue(),
    )
    reclaimed = service.reclaim_expired_scene_leases(now=now, grace_seconds=60)

    attempt = db_session.get(db_models.RenderAttempt, "att-running")
    assert reclaimed == 1
    assert attempt is not None
    assert attempt.status == "INTERRUPTED"
    assert attempt.finished_at is not None


class _NoopQueue:
    def enqueue_render_job(self, job_id: str) -> None:
        return None


def _build_service(db_session: Session) -> RenderJobService:
    return RenderJobService(
        db_session=db_session,
        floorplan_service=FloorPlanService(
            db_session=db_session,
            adapter=MockKujialeAdapter(),
            cache=KujialeCache(db_session),
        ),
        quota_service=QuotaService(db_session=db_session, daily_limit=3),
        queue=_NoopQueue(),
    )


def test_consumer_sees_only_selected_admin_sees_all_candidates(db_session: Session) -> None:
    job_id, scene_id = _make_job_with_scene(db_session)
    db_session.add_all(
        [
            db_models.RenderAsset(
                id="asset-selected",
                render_scene_id=scene_id,
                image_url="https://assets.test/selected.png",
                width=8,
                height=8,
                status="selected",
            ),
            db_models.RenderAsset(
                id="asset-rejected",
                render_scene_id=scene_id,
                image_url="https://assets.test/rejected.png",
                width=8,
                height=8,
                status="rejected",
            ),
        ]
    )
    scene = db_session.get(db_models.RenderScene, scene_id)
    scene.selected_asset_id = "asset-selected"
    db_session.commit()

    service = _build_service(db_session)

    consumer_job = service.get_render_job(user_id="user-x", job_id=job_id)
    consumer_assets = {a.id for a in consumer_job.scenes[0].assets}
    assert consumer_assets == {"asset-selected"}

    admin_job = service.get_admin_render_job(job_id=job_id)
    admin_assets = {a.id: a.status for a in admin_job.scenes[0].assets}
    assert admin_assets == {"asset-selected": "selected", "asset-rejected": "rejected"}


class _FailingSignStorage(RecordingStorage):
    def signed_url(self, path: str, expires_seconds: int) -> str:
        raise RuntimeError("sign failed")


@pytest.mark.parametrize(
    ("object_path", "storage", "resigned"),
    [
        ("render-jobs/j/scenes/a.png", RecordingStorage(), True),
        (None, RecordingStorage(), False),
        ("render-jobs/j/scenes/a.png", _FailingSignStorage(), False),
        ("render-jobs/j/scenes/a.png", None, False),
    ],
)
def test_render_asset_url_is_resigned_on_read(
    db_session: Session, object_path, storage, resigned
) -> None:
    job_id, scene_id = _make_job_with_scene(db_session)
    stored_url = "https://assets.test/old.png?exp=1&sig=expired"
    db_session.add(
        db_models.RenderAsset(
            id="asset-signed",
            render_scene_id=scene_id,
            image_url=stored_url,
            object_path=object_path,
            width=8,
            height=8,
            status="selected",
        )
    )
    db_session.get(db_models.RenderScene, scene_id).selected_asset_id = "asset-signed"
    db_session.commit()
    service = _build_service(db_session)
    service.storage = storage

    consumer = service.get_render_job(user_id="user-x", job_id=job_id)
    admin = service.get_admin_render_job(job_id=job_id)

    for job in (consumer, admin):
        url = job.scenes[0].assets[0].image_url
        if resigned:
            assert url.startswith(f"https://assets.test/{object_path}?expires=")
        else:
            assert url == stored_url


def test_render_asset_url_expiry_is_stable_within_window() -> None:
    day = 24 * 3600
    start = 20_000 * day
    times = (start, start + 5, start + day - 1)
    expiries = {t + _render_asset_url_expires_seconds(t) for t in times}
    assert expiries == {start + 2 * day}
    assert _render_asset_url_expires_seconds(start + day - 1) > day


def test_admin_detail_includes_full_execution_evidence(db_session: Session) -> None:
    job_id, scene_id = _make_job_with_scene(db_session)
    now = datetime.now(UTC)
    job = db_session.get(db_models.RenderJob, job_id)
    scene = db_session.get(db_models.RenderScene, scene_id)
    assert job is not None and scene is not None
    job.renderer_config_snapshot_json = {
        "version": "render-config-v1",
        "model": {"model": "wan2.7-image-pro", "protocol": "ali_multimodal"},
        "input_contract": {
            "control_bundle_schema_version": "control-bundle-v2",
            "structure_parser_version": "kujiale-opening-v3",
            "style_reference_recipe_version": "style-reference-v1",
        },
    }
    job.structure_snapshot.openings = [
        {
            "opening_kind": "window",
            "opening_subtype": "bay_window",
            "raw_type": "PBayWindow",
        }
    ]
    scene_spec = db_models.SceneSpecSnapshot(
        id="spec-admin-detail",
        tenant_id=DEFAULT_TENANT_ID,
        structure_snapshot_id=job.structure_snapshot_id,
        target_room_id="room-1",
        schema_version=1,
        canonical_rules_version="v1",
        content_hash="1" * 64,
        canonical_json=(
            '{"camera":{"fov":70},"design":{"style_reference":'
            '{"asset_id":"style-ref-1"}},"layout":{"items":[]}}'
        ),
        revision=1,
    )
    scene.scene_spec_snapshot_id = scene_spec.id
    attempt = db_models.RenderAttempt(
        id="attempt-admin-detail",
        render_scene_id=scene_id,
        attempt_type="generation",
        attempt_no=1,
        status="SUCCEEDED",
        model_protocol="ali_multimodal",
        model_name="wan2.7-image-pro",
        provider_request_id="provider-request-1",
        started_at=now,
        finished_at=now,
        duration_ms=1200,
        asset_id="asset-admin-detail",
        input_hash="2" * 64,
    )
    asset = db_models.RenderAsset(
        id="asset-admin-detail",
        render_scene_id=scene_id,
        image_url="https://assets.test/selected.png",
        width=1024,
        height=1024,
        status="selected",
        variant="ai_primary",
        content_hash="3" * 64,
        provenance_manifest_json={
            "generation_attempt_id": attempt.id,
            "control_maps_sent": [
                {
                    "order": 0,
                    "map_id": "map-whitebox",
                    "role": "whitebox",
                    "delivery": "model_input",
                    "content_hash": "4" * 64,
                    "object_path": (
                        f"render-jobs/{job_id}/control-maps/"
                        f"{scene_id}/1-00-whitebox-aaa111bbb222.png"
                    ),
                },
                {
                    "order": 1,
                    "map_id": "map-semantic",
                    "role": "semantic",
                    "delivery": "model_input",
                    "content_hash": "5" * 64,
                    "object_path": (
                        f"render-jobs/{job_id}/control-maps/"
                        f"{scene_id}/1-01-semantic-ccc333ddd444.png"
                    ),
                },
            ],
        },
    )
    scene.selected_asset_id = asset.id
    report = db_models.RenderQualityReport(
        id="report-admin-detail",
        tenant_id=DEFAULT_TENANT_ID,
        render_scene_id=scene_id,
        render_asset_id=asset.id,
        report_type="deterministic",
        schema_version="quality-report-v1",
        policy_version="quality-v1",
        mode="hard_gate",
        decision="PASS",
        input_hash="6" * 64,
        input_hashes_json={"asset_content_hash": "3" * 64},
        report_hash="7" * 64,
        rule_versions_json={"q0": "v1", "q1": "v1", "q2": "v1"},
        metrics_json={"q0": {"decision": "PASS"}},
        issues_json=[],
    )
    shadow_deterministic_report = db_models.RenderQualityReport(
        id="report-admin-shadow-deterministic",
        tenant_id=DEFAULT_TENANT_ID,
        render_scene_id=scene_id,
        render_asset_id=asset.id,
        report_type="deterministic",
        schema_version="quality-report-v2",
        policy_version="quality-shadow-v1",
        mode="shadow",
        decision="PASS",
        input_hash="a" * 64,
        input_hashes_json={"asset_content_hash": "3" * 64},
        report_hash="b" * 64,
        rule_versions_json={"q2": "v2"},
        metrics_json={"q2": {"decision": "PASS"}},
        issues_json=[],
    )
    shadow_semantic_report = db_models.RenderQualityReport(
        id="report-admin-shadow-semantic",
        tenant_id=DEFAULT_TENANT_ID,
        render_scene_id=scene_id,
        render_asset_id=asset.id,
        report_type="semantic",
        schema_version="semantic-quality-report-v1",
        policy_version="q3-semantic-shadow-v5",
        mode="shadow",
        decision="FAIL",
        input_hash="c" * 64,
        input_hashes_json={"asset_content_hash": "3" * 64},
        report_hash="d" * 64,
        rule_versions_json={"q3": "v1"},
        metrics_json={"q3": {"decision": "FAIL"}},
        issues_json=[
            {"code": "unexpected_opening", "message": "检测到意外开口"},
            {"issue_code": "camera_viewpoint_drift", "message": "机位偏移"},
        ],
    )
    decision = db_models.RenderRecoveryDecision(
        id="decision-admin-detail",
        tenant_id=DEFAULT_TENANT_ID,
        render_scene_id=scene_id,
        source_asset_id=asset.id,
        mode="execute",
        policy_version="recovery-v1",
        policy_hash="8" * 64,
        decision_hash="9" * 64,
        action="ACCEPT_PRIMARY",
        reason_code="quality_passed",
        decision_json={"action": "ACCEPT_PRIMARY"},
        provenance_json={"source": "candidate_orchestrator"},
    )
    decision_report = db_models.RenderRecoveryDecisionReport(
        id="decision-report-admin-detail",
        render_recovery_decision_id=decision.id,
        render_quality_report_id=report.id,
    )
    db_session.add_all(
        [
            scene_spec,
            attempt,
            asset,
            report,
            shadow_deterministic_report,
            shadow_semantic_report,
            decision,
            decision_report,
        ]
    )
    db_session.commit()

    storage = RecordingStorage()
    service = RenderJobService(
        db_session=db_session,
        floorplan_service=FloorPlanService(
            db_session=db_session,
            adapter=MockKujialeAdapter(),
            cache=KujialeCache(db_session),
        ),
        quota_service=QuotaService(db_session=db_session, daily_limit=3),
        queue=_NoopQueue(),
        storage=storage,
    )
    admin_job = service.get_admin_render_job(job_id=job_id)

    assert admin_job.renderer_config_snapshot == job.renderer_config_snapshot_json
    assert admin_job.input_profile.model_protocol == "ali_multimodal"
    assert admin_job.input_profile.model_name == "wan2.7-image-pro"
    assert admin_job.input_profile.input_recipe == "whitebox+semantic+style_ref"
    assert admin_job.input_profile.control_bundle_schema_version == "control-bundle-v2"
    assert admin_job.input_profile.structure_parser_version == "kujiale-opening-v3"
    assert admin_job.input_profile.kujiale_structure_types == ["PBayWindow"]
    response_scene = admin_job.scenes[0]
    assert response_scene.selected_asset_id == asset.id
    assert response_scene.result_state == "ai_result"
    assert response_scene.result_source == "ai_primary"
    assert response_scene.shadow_quality.status == "completed"
    assert response_scene.shadow_quality.decision == "FAIL"
    assert response_scene.shadow_quality.report_count == 2
    assert response_scene.shadow_quality.report_types == ["deterministic", "semantic"]
    assert response_scene.shadow_quality.issue_codes == [
        "camera_viewpoint_drift",
        "unexpected_opening",
    ]
    assert response_scene.shadow_quality.manual_review_status == "not_configured"
    assert len(admin_job.execution_details) == 1
    detail = admin_job.execution_details[0]
    assert detail.selected_asset_id == asset.id
    assert detail.scene_spec_snapshot is not None
    assert detail.scene_spec_snapshot.spec["camera"]["fov"] == 70
    assert [item.role for item in detail.control_maps] == ["whitebox", "semantic"]
    assert [item.map_id for item in detail.control_maps] == ["map-whitebox", "map-semantic"]
    assert [item.order for item in detail.control_maps] == [0, 1]
    assert all(item.object_path and item.image_url for item in detail.control_maps)
    assert all(item.object_path in item.image_url for item in detail.control_maps)
    assert all(
        f"{item.generation_attempt_no}-{item.role}.png" not in item.image_url
        for item in detail.control_maps
    )
    assert all("expires=3600" in item.image_url for item in detail.control_maps)
    assert detail.attempts[0].provider_request_id == "provider-request-1"
    assert detail.quality_reports[0].decision == "PASS"
    assert detail.recovery_decisions[0].action == "ACCEPT_PRIMARY"
    assert detail.recovery_decisions[0].quality_report_ids == [report.id]
