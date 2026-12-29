"""直通单跳渲染、多轮微调、超时自动退额、CAS 防覆盖、AIGC 元数据与线索关联测试。"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from io import BytesIO
from uuid import uuid4

import pytest
from PIL import Image, ImageDraw
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app.db import models as db_models
from app.db.base import Base
from app.domains.ai_models.models import AiModelConfig
from app.domains.leads.schemas import CreateConsultLeadRequest
from app.domains.leads.service import LeadService
from app.domains.quotas.service import QuotaService
from app.domains.rendering.aigc_metadata import extract_aigc_metadata, inject_aigc_metadata
from app.domains.rendering.image_validation import (
    BASE_IMAGE_HEIGHT,
    BASE_IMAGE_WIDTH,
    PORTRAIT_BASE_IMAGE_HEIGHT,
    PORTRAIT_BASE_IMAGE_WIDTH,
    PORTRAIT_OUTPUT_TARGET_HEIGHT,
    PORTRAIT_OUTPUT_TARGET_WIDTH,
    BaseImageValidationError,
    OutputImageValidationError,
    normalize_base_image,
    validate_base_image,
    validate_output_image,
)
from app.domains.rendering.pipeline import DirectRenderPipeline
from app.domains.rendering.prompt import build_direct_render_prompt
from app.domains.rendering.schemas import CreateDirectRenderJobPayload, RenderJobStatus
from app.domains.rendering.service import DirectRenderError, RenderJobService
from app.integrations.ai_render.base import AiRenderError, AiRenderRequest, AiRenderResult


class _MemoryStorage:
    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}

    def put_bytes(
        self, path: str, content_type: str, data: bytes, **_kwargs
    ) -> None:
        del content_type
        self.objects[path] = data

    def open_object(self, path: str):
        from app.core.storage import StorageDownload

        return StorageDownload(
            body=BytesIO(self.objects[path]),
            content_type="image/jpeg",
            content_length=len(self.objects[path]),
        )

    def signed_url(self, path: str, expires_seconds: int = 3600) -> str:
        return f"https://storage.test/{path}?expires={expires_seconds}"

    def delete_object(self, path: str) -> None:
        self.objects.pop(path, None)


class _DummyQueue:
    def __init__(self) -> None:
        self.enqueued: list[str] = []

    def enqueue_render_job(self, job_id: str) -> None:
        self.enqueued.append(job_id)


def _make_textured_image(width: int, height: int, fmt: str = "JPEG") -> bytes:
    img = Image.new("RGB", (width, height), (210, 200, 185))
    draw = ImageDraw.Draw(img)
    draw.rectangle([40, 40, width // 2, height - 40], fill=(80, 110, 140))
    draw.rectangle([width // 2 + 20, 120, width - 40, height - 80], fill=(170, 95, 65))
    draw.ellipse([width // 3, height // 3, width * 2 // 3, height * 2 // 3], fill=(45, 55, 65))
    buf = BytesIO()
    img.save(buf, format=fmt, quality=88)
    return buf.getvalue()


def _make_blank_jpeg(width: int = BASE_IMAGE_WIDTH, height: int = BASE_IMAGE_HEIGHT) -> bytes:
    img = Image.new("RGB", (width, height), (255, 255, 255))
    buf = BytesIO()
    img.save(buf, format="JPEG", quality=88)
    return buf.getvalue()


@pytest.fixture
def db_session():
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


def _seed_user_style_model(db_session):
    tenant_id = "system_default"
    user = db_models.User(id=str(uuid4()), openid=f"oid-{uuid4().hex[:8]}")
    style = db_models.StyleTemplate(
        id=f"style-{uuid4().hex[:8]}",
        code=f"modern-{uuid4().hex[:6]}",
        name="现代原木",
        description="原木温馨",
        enabled=True,
        prompt_config={"style_keywords": "原木, 温馨", "lighting_hints": "柔和自然光"},
    )
    model = AiModelConfig(
        id=str(uuid4()),
        tenant_id=tenant_id,
        name="wan-test",
        provider_preset="dashscope",
        protocol="ali_multimodal",
        endpoint_mode="base_url",
        endpoint="https://dashscope.aliyuncs.com",
        model_id="wan2.7-image",
        api_key_ciphertext="encrypted-dummy",
        is_default=True,
    )
    db_session.add_all([user, style, model])
    db_session.commit()
    return tenant_id, user, style


def test_aigc_metadata_roundtrip_jpeg_and_png():
    for fmt, mime in (("JPEG", "image/jpeg"), ("PNG", "image/png")):
        raw = _make_textured_image(320, 240, fmt=fmt)
        tagged = inject_aigc_metadata(
            raw,
            mime_type=mime,
            content_producer="wangjia-ai-interior",
            produce_id="job-123",
            content_propagator="wangjia-ai-interior",
            propagate_id="asset-456",
        )
        extracted = extract_aigc_metadata(tagged)
        assert extracted is not None
        assert extracted["AIGC"]["Label"] == "1"
        assert extracted["AIGC"]["ProduceID"] == "job-123"
        assert extracted["AIGC"]["PropagateID"] == "asset-456"


def test_image_validation_rules():
    valid_base = _make_textured_image(BASE_IMAGE_WIDTH, BASE_IMAGE_HEIGHT, "JPEG")
    assert validate_base_image(valid_base) == (BASE_IMAGE_WIDTH, BASE_IMAGE_HEIGHT)

    valid_portrait = _make_textured_image(
        PORTRAIT_BASE_IMAGE_WIDTH, PORTRAIT_BASE_IMAGE_HEIGHT, "JPEG"
    )
    assert validate_base_image(valid_portrait) == (
        PORTRAIT_BASE_IMAGE_WIDTH,
        PORTRAIT_BASE_IMAGE_HEIGHT,
    )

    # 真机不同 DPR 导出的 3:4 竖图（3× 1080×1440、2× 720×960）放行并可归一化到 960×1280
    iphone_3x = _make_textured_image(1080, 1440, "JPEG")
    assert validate_base_image(iphone_3x) == (1080, 1440)
    normalized = normalize_base_image(iphone_3x)
    assert validate_base_image(normalized) == (
        PORTRAIT_BASE_IMAGE_WIDTH,
        PORTRAIT_BASE_IMAGE_HEIGHT,
    )
    assert validate_base_image(_make_textured_image(720, 960, "JPEG")) == (720, 960)

    # 非 4:3 / 3:4 方图仍被拒绝
    with pytest.raises(BaseImageValidationError) as exc_square:
        validate_base_image(_make_textured_image(1000, 1000, "JPEG"))
    assert exc_square.value.code == "base_image_invalid_dimensions"

    with pytest.raises(BaseImageValidationError) as exc_blank:
        validate_base_image(_make_blank_jpeg())
    assert exc_blank.value.code == "base_image_blank"

    with pytest.raises(BaseImageValidationError) as exc_dim:
        validate_base_image(_make_textured_image(800, 600, "JPEG"))
    assert exc_dim.value.code == "base_image_invalid_dimensions"

    # 输出允许微小像素偏差（1536×1150 在 ±5% 容差与 ±3% 宽高比容差内）
    slight_diff = _make_textured_image(1536, 1150, "JPEG")
    assert validate_output_image(slight_diff) == (1536, 1150)

    # 3:4 竖幅输出校验通过
    portrait_output = _make_textured_image(
        PORTRAIT_OUTPUT_TARGET_WIDTH, PORTRAIT_OUTPUT_TARGET_HEIGHT, "JPEG"
    )
    assert validate_output_image(
        portrait_output,
        expected_size=(PORTRAIT_OUTPUT_TARGET_WIDTH, PORTRAIT_OUTPUT_TARGET_HEIGHT),
    ) == (PORTRAIT_OUTPUT_TARGET_WIDTH, PORTRAIT_OUTPUT_TARGET_HEIGHT)

    # 宽高比偏差过大被拒绝
    bad_aspect = _make_textured_image(1536, 1536, "JPEG")
    with pytest.raises(OutputImageValidationError):
        validate_output_image(bad_aspect)


def test_prompt_builder_initial_and_refinement():
    p1 = build_direct_render_prompt(
        room_label="客厅",
        style_name="现代原木",
        clay_categories=["沙发", "茶几", "壁挂电视"],
        has_style_ref=False,
    )
    assert "沙发、茶几、壁挂电视" in p1.prompt
    assert "现代原木" in p1.prompt

    p2 = build_direct_render_prompt(
        room_label="客厅",
        style_name="现代原木",
        user_prompt="把窗帘换成米白色亚麻，灯光更暖一点",
        is_refinement=True,
    )
    assert "把窗帘换成米白色亚麻" in p2.prompt
    assert "保持图1的相机视角" in p2.prompt


def test_direct_render_lifecycle_refinement_and_lead_link(db_session):
    tenant_id, user, style = _seed_user_style_model(db_session)
    storage = _MemoryStorage()
    queue = _DummyQueue()
    quota = QuotaService(db_session, daily_limit=5)
    service = RenderJobService(db_session, quota_service=quota, queue=queue, storage=storage)

    # 1. 空白底图拦截且不扣额度
    with pytest.raises(DirectRenderError) as exc:
        service.create_direct_render_job(
            user_id=user.id,
            tenant_id=tenant_id,
            payload=CreateDirectRenderJobPayload(
                room_id="r1",
                room_label="客厅",
                style_template_id=style.id,
                clay_categories=["沙发", "茶几"],
            ),
            base_image_bytes=_make_blank_jpeg(),
        )
    assert exc.value.code == "base_image_blank"
    assert quota.get_today_quota(user.id).remaining == 5

    # 2. 合法底图建单 + 幂等复用
    base_jpg = _make_textured_image(BASE_IMAGE_WIDTH, BASE_IMAGE_HEIGHT, "JPEG")
    payload = CreateDirectRenderJobPayload(
        user_plan_id="plan-1",
        room_id="r1",
        room_label="客厅",
        focal_zone="living",
        style_template_id=style.id,
        clay_categories=["沙发", "茶几"],
    )
    job = service.create_direct_render_job(
        user_id=user.id,
        tenant_id=tenant_id,
        payload=payload,
        base_image_bytes=base_jpg,
        idempotency_key="idem-1",
    )
    assert job.status == RenderJobStatus.QUEUED
    assert job.version == 1
    assert quota.get_today_quota(user.id).remaining == 4

    # 同幂等键直接返回原任务
    same = service.create_direct_render_job(
        user_id=user.id,
        tenant_id=tenant_id,
        payload=payload,
        base_image_bytes=base_jpg,
        idempotency_key="idem-1",
    )
    assert same.id == job.id

    # 3. 执行直通管线（模拟供应商返回 1536×1150 微小像素偏差）
    output_jpg = _make_textured_image(1536, 1150, "JPEG")

    class _FakeAdapter:
        def render_scene(self, req: AiRenderRequest) -> AiRenderResult:
            assert req.control_maps[0].inline_bytes is not None
            return AiRenderResult(
                image_url="ali-multimodal://ok",
                image_bytes=output_jpg,
                mime_type="image/jpeg",
                width=1536,
                height=1150,
                provider_request_id="req-ok-1",
            )

    pipeline = DirectRenderPipeline(db_session, storage, adapter_override=_FakeAdapter())
    assert pipeline.run(job.id) == RenderJobStatus.SUCCEEDED.value

    done = service.get_render_job(user.id, job.id)
    assert done.status == RenderJobStatus.SUCCEEDED
    assert done.result_image_url is not None
    # 验证已写入 GB 45438-2025 AIGC 元数据
    saved_asset = db_session.scalar(select(db_models.RenderAsset))
    assert saved_asset is not None
    meta = extract_aigc_metadata(storage.objects[saved_asset.object_path])
    assert meta is not None and meta["AIGC"]["ProduceID"] == job.id

    # 4. 多轮微调（v2 关联 root_job_id）
    v2 = service.create_direct_render_job(
        user_id=user.id,
        tenant_id=tenant_id,
        payload=CreateDirectRenderJobPayload(
            user_plan_id="plan-1",
            room_id="r1",
            room_label="客厅",
            style_template_id=style.id,
            parent_job_id=job.id,
            user_prompt="灯光调暖一点，换浅灰地毯",
        ),
        base_image_bytes=None,
    )
    assert v2.version == 2
    assert v2.parent_job_id == job.id
    assert v2.root_job_id == job.id
    assert pipeline.run(v2.id) == RenderJobStatus.SUCCEEDED.value

    # 5. 咨询线索关联效果图
    lead = LeadService(db_session, storage=storage).create_lead(
        user.id,
        CreateConsultLeadRequest(
            phone="13800138000",
            contact_name="王先生",
            city="上海",
            render_job_id=v2.id,
            user_plan_id="plan-1",
        ),
    )
    assert lead.render_job_id == v2.id
    assert lead.user_plan_id == "plan-1"
    assert lead.style_template_id == style.id
    assert lead.render_image_url is not None


def test_timeout_auto_refund_and_cas_rejects_late_result(db_session):
    tenant_id, user, style = _seed_user_style_model(db_session)
    storage = _MemoryStorage()
    quota = QuotaService(db_session, daily_limit=5)
    service = RenderJobService(
        db_session, quota_service=quota, queue=_DummyQueue(), storage=storage
    )

    base_jpg = _make_textured_image(BASE_IMAGE_WIDTH, BASE_IMAGE_HEIGHT, "JPEG")
    job = service.create_direct_render_job(
        user_id=user.id,
        tenant_id=tenant_id,
        payload=CreateDirectRenderJobPayload(
            room_id="r-timeout",
            room_label="主卧",
            style_template_id=style.id,
        ),
        base_image_bytes=base_jpg,
    )
    assert quota.get_today_quota(user.id).remaining == 4

    # 模拟 Worker 正在调用供应商期间，定时任务判定超时并自动退额
    output_jpg = _make_textured_image(1536, 1152, "JPEG")

    class _SlowAdapter:
        def render_scene(self, req: AiRenderRequest) -> AiRenderResult:
            # 模拟任务已超时 20 分钟
            future = datetime.now(UTC) + timedelta(minutes=20)
            expired = service.expire_stale_jobs(now=future)
            assert expired == 1
            return AiRenderResult(
                image_url="ali-multimodal://late",
                image_bytes=output_jpg,
                mime_type="image/jpeg",
                width=1536,
                height=1152,
                provider_request_id="req-late",
            )

    pipeline = DirectRenderPipeline(db_session, storage, adapter_override=_SlowAdapter())
    result_status = pipeline.run(job.id)
    assert result_status == "DISCARDED"

    # 任务保持 FAILED，额度已退回 5 次
    final_job = service.get_render_job(user.id, job.id)
    assert final_job.status == RenderJobStatus.FAILED
    assert final_job.failure_code == "job_timeout"
    assert quota.get_today_quota(user.id).remaining == 5


def test_provider_failure_auto_refunds_quota(db_session):
    tenant_id, user, style = _seed_user_style_model(db_session)
    storage = _MemoryStorage()
    quota = QuotaService(db_session, daily_limit=5)
    service = RenderJobService(
        db_session, quota_service=quota, queue=_DummyQueue(), storage=storage
    )

    job = service.create_direct_render_job(
        user_id=user.id,
        tenant_id=tenant_id,
        payload=CreateDirectRenderJobPayload(
            room_id="r-fail",
            room_label="书房",
            style_template_id=style.id,
        ),
        base_image_bytes=_make_textured_image(BASE_IMAGE_WIDTH, BASE_IMAGE_HEIGHT, "JPEG"),
    )
    assert quota.get_today_quota(user.id).remaining == 4

    class _FailingAdapter:
        def render_scene(self, req: AiRenderRequest) -> AiRenderResult:
            raise AiRenderError("upstream 500")

    pipeline = DirectRenderPipeline(db_session, storage, adapter_override=_FailingAdapter())
    assert pipeline.run(job.id) == RenderJobStatus.FAILED.value
    assert quota.get_today_quota(user.id).remaining == 5


def test_portrait_3_4_direct_render_and_refinement_inherits_ratio(db_session):
    tenant_id, user, style = _seed_user_style_model(db_session)
    storage = _MemoryStorage()
    quota = QuotaService(db_session, daily_limit=5)
    service = RenderJobService(
        db_session, quota_service=quota, queue=_DummyQueue(), storage=storage
    )

    portrait_base = _make_textured_image(
        PORTRAIT_BASE_IMAGE_WIDTH, PORTRAIT_BASE_IMAGE_HEIGHT, "JPEG"
    )
    job = service.create_direct_render_job(
        user_id=user.id,
        tenant_id=tenant_id,
        payload=CreateDirectRenderJobPayload(
            user_plan_id="plan-portrait",
            room_id="r-portrait",
            room_label="客厅",
            style_template_id=style.id,
            clay_categories=["沙发"],
        ),
        base_image_bytes=portrait_base,
    )

    portrait_output = _make_textured_image(
        PORTRAIT_OUTPUT_TARGET_WIDTH, PORTRAIT_OUTPUT_TARGET_HEIGHT, "JPEG"
    )
    seen_sizes: list[tuple[int, int] | None] = []

    class _PortraitAdapter:
        def render_scene(self, req: AiRenderRequest) -> AiRenderResult:
            seen_sizes.append(req.requested_output_size)
            return AiRenderResult(
                image_url="ali-multimodal://portrait-ok",
                image_bytes=portrait_output,
                mime_type="image/jpeg",
                width=PORTRAIT_OUTPUT_TARGET_WIDTH,
                height=PORTRAIT_OUTPUT_TARGET_HEIGHT,
                provider_request_id="req-portrait",
            )

    pipeline = DirectRenderPipeline(db_session, storage, adapter_override=_PortraitAdapter())
    assert pipeline.run(job.id) == RenderJobStatus.SUCCEEDED.value
    assert seen_sizes[-1] == (PORTRAIT_OUTPUT_TARGET_WIDTH, PORTRAIT_OUTPUT_TARGET_HEIGHT)

    # 基于 3:4 竖图发起多轮微调，不传底图也应自动继承 3:4 竖幅目标尺寸
    refined = service.create_direct_render_job(
        user_id=user.id,
        tenant_id=tenant_id,
        payload=CreateDirectRenderJobPayload(
            user_plan_id="plan-portrait",
            room_id="r-portrait",
            room_label="客厅",
            style_template_id=style.id,
            parent_job_id=job.id,
            user_prompt="灯光再柔和一点",
        ),
        base_image_bytes=None,
    )
    assert pipeline.run(refined.id) == RenderJobStatus.SUCCEEDED.value
    assert seen_sizes[-1] == (PORTRAIT_OUTPUT_TARGET_WIDTH, PORTRAIT_OUTPUT_TARGET_HEIGHT)
