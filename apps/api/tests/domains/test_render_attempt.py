from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session, sessionmaker

import app.domains.rendering.pipeline as pipeline_module
from app.core.storage import StorageObject
from app.core.tenancy import DEFAULT_TENANT_ID
from app.db import models as db_models
from app.db.base import Base
from app.domains.floorplans.service import FloorPlanService
from app.domains.quotas.service import QuotaService
from app.domains.rendering.pipeline import RenderPipeline
from app.domains.rendering.quality import QualityCheckError, QualityIssue
from app.domains.rendering.schemas import RenderJobStatus, RenderSceneStatus
from app.domains.rendering.service import RenderJobService
from app.integrations.ai_render.base import AiRenderError, AiRenderRequest, AiRenderResult
from app.integrations.kujiale.cache import KujialeCache
from app.integrations.kujiale.mock import MockKujialeAdapter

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


def _make_job_with_scene(db_session: Session) -> tuple[str, str]:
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


def test_wireframe_leak_rejected_before_delivery(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """线框泄漏在非 execute 路径落库前被交付闸拒绝，不直达用户可见结果。

    execute 路径由 candidate-first 的 Q2/Q3 候选闸承担拦截；off/plan_only 没有
    该闸，必须恢复落库前硬拒绝以维持既有交付语义（P2 审核裁决）。被拒绝时
    attempt 落 QUALITY_REJECTED、不产出 selected 资产、场景失败。
    """
    monkeypatch.setattr(
        pipeline_module, "looks_like_wireframe_leak", lambda image_bytes: True
    )
    job_id, scene_id = _make_job_with_scene(db_session)

    RenderPipeline(
        db_session=db_session,
        renderer=SuccessRenderer(),
        storage=RecordingStorage(),
        model_snapshot=MODEL_SNAPSHOT,
    ).run(job_id)

    attempt = db_session.scalar(select(db_models.RenderAttempt))
    selected = db_session.scalar(
        select(db_models.RenderAsset).where(db_models.RenderAsset.status == "selected")
    )
    scene = db_session.get(db_models.RenderScene, scene_id)
    assert attempt is not None and attempt.status == "QUALITY_REJECTED"
    assert selected is None
    assert scene is not None and scene.status == RenderSceneStatus.FAILED.value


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
