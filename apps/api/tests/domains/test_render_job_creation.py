from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session, sessionmaker

from app.core.tenancy import DEFAULT_TENANT_ID
from app.db import models as db_models
from app.db.base import Base
from app.domains.floorplans.service import FloorPlanNotFoundError, FloorPlanService
from app.domains.outbox.models import OutboxEvent
from app.domains.quotas.service import QuotaExceededError, QuotaService
from app.domains.rendering.schemas import (
    CreateRenderJobRequest,
    RenderJobStatus,
    RenderRoomNameOverride,
    RenderSceneStatus,
    RoomCameraOverride,
)
from app.domains.rendering.service import (
    NoRenderableRoomsError,
    RenderJobNotFoundError,
    RenderJobService,
    StructureSemanticInvalidError,
    StyleTemplateUnavailableError,
)
from app.domains.scenes.freezing import SceneSpecFreezeError
from app.domains.styles.seed import seed_default_style_templates
from app.integrations.kujiale.cache import KujialeCache
from app.integrations.kujiale.mock import MockKujialeAdapter
from tests.helpers.ai_models import seed_default_ai_model


class FakeRenderJobQueue:
    def __init__(self) -> None:
        self.enqueued_job_ids: list[str] = []

    def enqueue_render_job(self, job_id: str) -> None:
        self.enqueued_job_ids.append(job_id)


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


@pytest.fixture
def user(db_session: Session) -> db_models.User:
    user = db_models.User(id="user-001", openid="mock-openid-001")
    db_session.add(user)
    db_session.commit()
    return user


@pytest.fixture(autouse=True)
def default_ai_model(db_session: Session) -> None:
    seed_default_ai_model(db_session)


def build_service(
    db_session: Session,
    daily_limit: int = 2,
) -> tuple[RenderJobService, FakeRenderJobQueue]:
    queue = FakeRenderJobQueue()
    floorplan_service = FloorPlanService(
        db_session=db_session,
        adapter=MockKujialeAdapter(),
        cache=KujialeCache(db_session),
    )
    quota_service = QuotaService(db_session=db_session, daily_limit=daily_limit)
    service = RenderJobService(
        db_session=db_session,
        floorplan_service=floorplan_service,
        quota_service=quota_service,
        queue=queue,
    )
    return service, queue


def create_request(
    plan_id: str = "kjl-sz-sunshine-a2",
    style_template_id: str = "style-modern-minimal",
    binding_preparation_token: str = "bnd2.placeholder.sig",
    structure_snapshot_id: str | None = None,
) -> CreateRenderJobRequest:
    return CreateRenderJobRequest(
        plan_id=plan_id,
        style_template_id=style_template_id,
        structure_room_ids=["843"],
        structure_snapshot_id=structure_snapshot_id,
        binding_preparation_token=binding_preparation_token,
        room_cameras=[
            RoomCameraOverride(
                room_id="843",
                eye_x_mm=-17800,
                eye_y_mm=-1700,
                target_x_mm=-14500,
                target_y_mm=500,
                eye_height_mm=1600,
                target_height_mm=1000,
                fov_horizontal_deg=65,
            )
        ],
    )


def prepared_create_request(
    db_session: Session,
    service: RenderJobService,
    user_id: str,
    tenant_id: str = DEFAULT_TENANT_ID,
    *,
    plan_id: str = "kjl-sz-sunshine-a2",
    style_template_id: str = "style-modern-minimal",
    structure_room_ids: list[str] | None = None,
    expires_at=None,
    monkeypatch=None,
) -> CreateRenderJobRequest:
    """BINDING-CONTEXT-001-C：先为 plan 建快照并 prepare，再返回带合法 token 的 request。

    create_render_job 走显式 structure_snapshot_id 路径，与 prepare 用同一快照，
    保证 binding-set token scope 校验通过。structure_room_ids 默认取快照首个房间。
    传入 monkeypatch 时顺带 mock 用户相机几何校验（测试用占位相机坐标，避免越界）。
    """
    from app.domains.rendering.binding_preparation import BindingPreparationService

    if monkeypatch is not None:
        import app.domains.rendering.perspective as _persp

        monkeypatch.setattr(_persp, "validate_user_camera", lambda *a, **k: None)
        monkeypatch.setattr(_persp, "validate_user_camera_xy", lambda *a, **k: None)
        monkeypatch.setattr(
            "app.domains.scenes.freezing.validate_user_camera", lambda *a, **k: None
        )
        monkeypatch.setattr(
            "app.domains.scenes.builder.validate_user_camera", lambda *a, **k: None
        )
        monkeypatch.setattr(
            "app.domains.scenes.builder.validate_user_camera_xy", lambda *a, **k: None
        )
        monkeypatch.setattr(
            "app.domains.rendering.viewport_contract.validate_user_camera",
            lambda *a, **k: None,
        )

    if db_session.get(db_models.StyleTemplate, style_template_id) is None:
        seed_default_style_templates(db_session)
    created = service.floorplan_service.create_snapshots(plan_id)
    structure_snapshot_id = created.structure_snapshot.id
    # 取快照首个房间作为渲染目标（不同 mock plan 房间 id 不同，避免硬编码）。
    first_room_id = (created.structure_snapshot.rooms or [{}])[0].get("roomId") or "843"
    selected = (
        structure_room_ids if structure_room_ids is not None else [first_room_id]
    )
    _, token = BindingPreparationService(db_session).prepare(
        user_id=user_id,
        tenant_id=tenant_id,
        structure_snapshot_id=structure_snapshot_id,
        style_template_id=style_template_id,
        structure_room_ids=selected,
        expires_at=expires_at,
    )
    db_session.commit()
    request = create_request(
        plan_id=plan_id,
        style_template_id=style_template_id,
        binding_preparation_token=token,
        structure_snapshot_id=structure_snapshot_id,
    )
    return request.model_copy(
        update={
            "structure_room_ids": selected,
            "room_cameras": [
                RoomCameraOverride(
                    room_id=room_id,
                    eye_x_mm=-17800,
                    eye_y_mm=-1700,
                    target_x_mm=-14500,
                    target_y_mm=500,
                    eye_height_mm=1600,
                    target_height_mm=1000,
                    fov_horizontal_deg=65,
                )
                for room_id in selected
            ],
        }
    )


def room_types(scenes: Sequence) -> list[str]:
    return [scene.room_type for scene in scenes]


def test_create_render_job_persists_job_scenes_quota_and_queue(
    db_session: Session,
    user: db_models.User,
) -> None:
    service, queue = build_service(db_session)

    job = service.create_render_job(
        user.id,
        prepared_create_request(db_session, service, user.id),
        tenant_id=DEFAULT_TENANT_ID,
    )

    render_job_count = db_session.scalar(select(func.count()).select_from(db_models.RenderJob))
    scene_count = db_session.scalar(select(func.count()).select_from(db_models.RenderScene))
    ledger_count = db_session.scalar(
        select(func.count()).select_from(db_models.DailyQuotaLedger)
    )
    ledger = db_session.scalar(select(db_models.DailyQuotaLedger))

    outbox_count = db_session.scalar(select(func.count()).select_from(OutboxEvent))
    outbox_event = db_session.scalar(
        select(OutboxEvent).where(OutboxEvent.event_type == "render.job.enqueue")
    )

    assert render_job_count == 1
    assert scene_count == 1
    assert ledger_count == 1
    assert ledger is not None
    assert ledger.render_job_id == job.id
    assert ledger.entry_type == "debit"
    assert ledger.idempotency_key == f"debit:{job.id}"
    assert outbox_count == 1
    assert outbox_event is not None
    assert outbox_event.aggregate_id == job.id
    assert outbox_event.status == "published"
    assert queue.enqueued_job_ids == [job.id]
    stored_job = db_session.get(db_models.RenderJob, job.id)
    assert stored_job is not None
    assert job.user_id == user.id
    assert job.status == RenderJobStatus.QUEUED
    assert job.floor_plan_snapshot is not None
    assert job.floor_plan_snapshot.source_plan_id == "kjl-sz-sunshine-a2"
    assert job.structure_snapshot is not None
    assert job.structure_snapshot.rooms
    assert job.style_template is not None
    assert job.style_template.code == "modern_minimal"
    assert room_types(job.scenes) == ["未命名"]
    assert [scene.status for scene in job.scenes] == [
        RenderSceneStatus.PENDING,
    ]
    assert job.completed_scene_count == 0
    assert job.failed_scene_count == 0


def test_create_render_job_requires_complete_user_camera_before_persisting(
    db_session: Session,
    user: db_models.User,
) -> None:
    service, queue = build_service(db_session)

    with pytest.raises(SceneSpecFreezeError) as exc:
        service.create_render_job(
            user.id,
            CreateRenderJobRequest(
                plan_id="kjl-sz-sunshine-a2",
                style_template_id="style-modern-minimal",
                structure_room_ids=["843"],
                binding_preparation_token="bnd2.placeholder.sig",
            ),
            tenant_id=DEFAULT_TENANT_ID,
        )

    assert exc.value.code == "input_camera_required"
    assert db_session.scalar(
        select(func.count()).select_from(db_models.RenderJob)
    ) == 0
    assert db_session.scalar(
        select(func.count()).select_from(db_models.RenderScene)
    ) == 0
    assert db_session.scalar(
        select(func.count()).select_from(db_models.DailyQuotaLedger)
    ) == 0
    assert queue.enqueued_job_ids == []


def test_create_render_job_persists_explicit_tenant_id(
    db_session: Session,
    user: db_models.User,
) -> None:
    service, _ = build_service(db_session)

    job = service.create_render_job(
        user.id,
        prepared_create_request(db_session, service, user.id),
        tenant_id=DEFAULT_TENANT_ID,
    )

    persisted_job = db_session.get(db_models.RenderJob, job.id)
    assert persisted_job is not None
    assert persisted_job.tenant_id == DEFAULT_TENANT_ID


def test_create_render_job_uses_room_name_overrides(
    db_session: Session,
    user: db_models.User,
) -> None:
    service, _ = build_service(db_session)

    job = service.create_render_job(
        user.id,
        prepared_create_request(db_session, service, user.id).model_copy(
            update={
                "room_name_overrides": [
                    RenderRoomNameOverride(room_id="843", name="客餐厅")
                ]
            }
        ),
        tenant_id=DEFAULT_TENANT_ID,
    )

    assert room_types(job.scenes) == ["客餐厅"]


def test_create_render_job_binds_explicit_structure_snapshot(
    db_session: Session,
    user: db_models.User,
) -> None:
    # 显式 snapshot 优先于「最新快照」:布局确认页的覆盖必须跟出图绑定同一结构
    from app.domains.rendering.service import StructureSnapshotPlanMismatchError

    service, _ = build_service(db_session)
    first = service.floorplan_service.create_snapshots("kjl-sz-sunshine-a2")
    cached = db_session.scalar(
        select(db_models.KujialeStructure).where(
            db_models.KujialeStructure.plan_id == "kjl-sz-sunshine-a2"
        )
    )
    assert cached is not None
    cached.elements = [*(cached.elements or []), {"id": "new-version-element"}]
    db_session.commit()
    # 上游结构变化会创建新版本；显式绑定仍必须准确使用客户端传入的旧快照。
    second = service.floorplan_service.create_snapshots("kjl-sz-sunshine-a2")
    assert first.structure_snapshot.id != second.structure_snapshot.id

    # 为 first（旧）快照 prepare，create 绑定同一快照，token scope 才一致。
    from app.domains.rendering.binding_preparation import BindingPreparationService

    seed_default_style_templates(db_session)
    _, token = BindingPreparationService(db_session).prepare(
        user_id=user.id,
        tenant_id=DEFAULT_TENANT_ID,
        structure_snapshot_id=first.structure_snapshot.id,
        style_template_id="style-modern-minimal",
        structure_room_ids=["843"],
    )
    db_session.commit()
    job = service.create_render_job(
        user.id,
        create_request(
            binding_preparation_token=token,
            structure_snapshot_id=first.structure_snapshot.id,
        ),
        tenant_id=DEFAULT_TENANT_ID,
    )

    assert job.structure_snapshot is not None
    assert job.structure_snapshot.id == first.structure_snapshot.id

    with pytest.raises(StructureSnapshotPlanMismatchError):
        service.create_render_job(
            user.id,
            CreateRenderJobRequest(
                plan_id="kjl-sz-sunshine-b1",
                style_template_id="style-modern-minimal",
                structure_snapshot_id=first.structure_snapshot.id,
                binding_preparation_token="bnd2.placeholder.sig",
            ),
            tenant_id=DEFAULT_TENANT_ID,
        )


def test_explicit_derived_structure_snapshot_is_scoped_to_creator(
    db_session: Session,
    user: db_models.User,
) -> None:
    from app.domains.rendering.service import StructureSnapshotNotFoundError

    service, _ = build_service(db_session)
    created = service.floorplan_service.create_snapshots("kjl-sz-sunshine-a2")
    source = db_session.get(
        db_models.StructureSnapshot,
        created.structure_snapshot.id,
    )
    assert source is not None
    derived = db_models.StructureSnapshot(
        id="derived-owner-only",
        floor_plan_snapshot_id=source.floor_plan_snapshot_id,
        rooms=source.rooms,
        walls=source.walls,
        openings=source.openings,
        element_mesh_summary=source.element_mesh_summary,
        source_structure_snapshot_id=source.id,
        created_by_user_id=user.id,
        edit_revision=1,
        edit_request_id="derived-owner-request",
        edit_operations=[],
    )
    db_session.add(derived)
    db_session.commit()

    _, resolved = service._resolve_explicit_structure_snapshot(
        "kjl-sz-sunshine-a2",
        derived.id,
        user_id=user.id,
    )
    assert resolved.id == derived.id
    projected = service._to_structure_snapshot_schema(resolved)
    assert projected is not None
    assert projected.source_structure_snapshot_id == source.id
    assert projected.created_by_user_id == user.id
    assert projected.edit_revision == 1
    assert projected.edit_request_id == "derived-owner-request"
    assert projected.edit_operations == []

    from app.domains.rendering.binding_preparation import BindingPreparationService

    seed_default_style_templates(db_session)
    _, derived_token = BindingPreparationService(db_session).prepare(
        user_id=user.id,
        tenant_id=DEFAULT_TENANT_ID,
        structure_snapshot_id=derived.id,
        style_template_id="style-modern-minimal",
        structure_room_ids=["843"],
    )
    db_session.commit()
    job = service.create_render_job(
        user.id,
        create_request(
            binding_preparation_token=derived_token,
            structure_snapshot_id=derived.id,
        ),
        tenant_id=DEFAULT_TENANT_ID,
    )
    assert job.structure_snapshot is not None
    assert job.structure_snapshot.id == derived.id
    assert job.structure_snapshot.source_structure_snapshot_id == source.id
    scene_spec = db_session.scalar(
        select(db_models.SceneSpecSnapshot).where(
            db_models.SceneSpecSnapshot.structure_snapshot_id == derived.id
        )
    )
    assert scene_spec is not None

    with pytest.raises(StructureSnapshotNotFoundError):
        service._resolve_explicit_structure_snapshot(
            "kjl-sz-sunshine-a2",
            derived.id,
            user_id="another-user",
        )


def test_implicit_render_snapshot_reuse_excludes_user_derived_snapshot(
    db_session: Session,
    user: db_models.User,
) -> None:
    service, _ = build_service(db_session)
    created = service.floorplan_service.create_snapshots("kjl-sz-sunshine-a2")
    source = db_session.get(
        db_models.StructureSnapshot,
        created.structure_snapshot.id,
    )
    assert source is not None
    derived = db_models.StructureSnapshot(
        id="zz-derived-newer",
        floor_plan_snapshot_id=source.floor_plan_snapshot_id,
        rooms=source.rooms,
        walls=source.walls,
        openings=source.openings,
        element_mesh_summary=source.element_mesh_summary,
        source_structure_snapshot_id=source.id,
        created_by_user_id=user.id,
        edit_revision=1,
        edit_request_id="derived-reuse-request",
        edit_operations=[],
    )
    db_session.add(derived)
    db_session.commit()

    reusable = service._find_reusable_snapshots("kjl-sz-sunshine-a2")

    assert reusable is not None
    assert reusable[1].id == source.id


def test_resolve_initial_scene_rooms_filters_to_selected(
    db_session: Session,
) -> None:
    # 逐空间过滤核心:整户返回全部;选中子集只留子集;选不存在的返回空(不兜底成 fallback 场景)
    service, _ = build_service(db_session)
    snapshot = SimpleNamespace(
        rooms=[
            {"roomId": "203", "roomType": "客餐厅"},
            {"roomId": "1733", "roomType": "主卧"},
            {"roomId": "531", "roomType": "次卧"},
        ]
    )
    assert [rid for rid, _ in service._resolve_initial_scene_rooms(snapshot, {})] == [
        "203",
        "1733",
        "531",
    ]
    assert service._resolve_initial_scene_rooms(snapshot, {}, {"1733"}) == [("1733", "主卧")]
    assert service._resolve_initial_scene_rooms(snapshot, {}, {"9999"}) == []


def test_create_render_job_renders_only_selected_rooms(
    db_session: Session,
    user: db_models.User,
) -> None:
    service, queue = build_service(db_session)

    job = service.create_render_job(
        user.id,
        prepared_create_request(db_session, service, user.id),
        tenant_id=DEFAULT_TENANT_ID,
    )

    scenes = db_session.scalars(
        select(db_models.RenderScene).where(db_models.RenderScene.render_job_id == job.id)
    ).all()
    assert [scene.structure_room_id for scene in scenes] == ["843"]
    assert queue.enqueued_job_ids == [job.id]


def test_create_render_job_persists_room_camera_params(
    db_session: Session,
    user: db_models.User,
) -> None:
    # 所见即所得机位:选定房间的机位写入 scene.camera_params,供 pipeline 控制图使用
    # 机位必须在目标房间内(建单冻结前统一校验,非法 → 422;room 843 bbox
    # x∈[-18357,-11055], y∈[-2181,2843])
    service, _ = build_service(db_session)

    prepared = prepared_create_request(db_session, service, user.id)
    job = service.create_render_job(
        user.id,
        prepared.model_copy(
            update={
                "room_cameras": [
                    RoomCameraOverride(
                        room_id="843",
                        eye_x_mm=-17000.0,
                        eye_y_mm=-1000.0,
                        target_x_mm=-12000.0,
                        target_y_mm=2000.0,
                        eye_height_mm=1600,
                        target_height_mm=1000,
                        fov_horizontal_deg=65,
                    )
                ]
            }
        ),
        tenant_id=DEFAULT_TENANT_ID,
    )

    scene = db_session.scalars(
        select(db_models.RenderScene).where(db_models.RenderScene.render_job_id == job.id)
    ).one()
    assert scene.camera_params == {
        "v": 3,
        "eye": [-17000.0, -1000.0],
        "target": [-12000.0, 2000.0],
        "eye_height_mm": 1600.0,
        "target_height_mm": 1000.0,
        "fov_horizontal_deg": 65.0,
        "selection_mode": "user",
    }


def test_create_render_job_rejects_unknown_selected_room(
    db_session: Session,
    user: db_models.User,
) -> None:
    service, queue = build_service(db_session)

    with pytest.raises(NoRenderableRoomsError):
        service.create_render_job(
            user.id,
            CreateRenderJobRequest(
                plan_id="kjl-sz-sunshine-a2",
                style_template_id="style-modern-minimal",
                structure_room_ids=["does-not-exist"],
                binding_preparation_token="bnd2.placeholder.sig",
            ),
            tenant_id=DEFAULT_TENANT_ID,
        )

    # 拒绝时不建 job、不入队、不扣配额
    assert db_session.scalar(select(func.count()).select_from(db_models.RenderJob)) == 0
    assert queue.enqueued_job_ids == []
    assert db_session.scalar(select(func.count()).select_from(db_models.DailyQuotaLedger)) == 0


def test_expire_stale_jobs_marks_active_jobs_expired(
    db_session: Session,
    user: db_models.User,
    monkeypatch,
) -> None:
    service, _ = build_service(db_session)
    now = datetime(2026, 5, 18, 12, 0, tzinfo=UTC)
    stale_queued = service.create_render_job(
        user.id,
        prepared_create_request(db_session, service, user.id, monkeypatch=monkeypatch),
        tenant_id=DEFAULT_TENANT_ID,
    )
    fresh_queued = service.create_render_job(
        user.id,
        prepared_create_request(
            db_session,
            service,
            user.id,
            plan_id="kjl-sz-sunshine-b1",
            monkeypatch=monkeypatch,
        ),
        tenant_id=DEFAULT_TENANT_ID,
    )
    stale_rendering = db_models.RenderJob(
        id="job-rendering-stale",
        tenant_id=DEFAULT_TENANT_ID,
        user_id=user.id,
        style_template_id="style-modern-minimal",
        status=RenderJobStatus.RENDERING.value,
        updated_at=now - timedelta(minutes=45),
    )
    terminal_job = db_models.RenderJob(
        id="job-succeeded-stale",
        tenant_id=DEFAULT_TENANT_ID,
        user_id=user.id,
        style_template_id="style-modern-minimal",
        status=RenderJobStatus.SUCCEEDED.value,
        updated_at=now - timedelta(minutes=45),
    )
    db_session.add_all([stale_rendering, terminal_job])
    db_session.commit()

    stale_queued_row = db_session.get(db_models.RenderJob, stale_queued.id)
    fresh_queued_row = db_session.get(db_models.RenderJob, fresh_queued.id)
    assert stale_queued_row is not None
    assert fresh_queued_row is not None
    stale_queued_row.updated_at = now - timedelta(minutes=45)
    fresh_queued_row.updated_at = now - timedelta(minutes=5)
    db_session.commit()

    expired_count = service.expire_stale_jobs(now=now, expire_after_minutes=30)

    assert expired_count == 2
    assert db_session.get(db_models.RenderJob, stale_queued.id).status == (
        RenderJobStatus.EXPIRED.value
    )
    assert db_session.get(db_models.RenderJob, "job-rendering-stale").status == (
        RenderJobStatus.EXPIRED.value
    )
    assert db_session.get(db_models.RenderJob, fresh_queued.id).status == (
        RenderJobStatus.QUEUED.value
    )
    assert db_session.get(db_models.RenderJob, "job-succeeded-stale").status == (
        RenderJobStatus.SUCCEEDED.value
    )


def _make_stale_rendering_job_with_scene(
    db_session: Session,
    service: RenderJobService,
    user: db_models.User,
    now: datetime,
    *,
    lease_expires_at: datetime,
) -> tuple[str, str]:
    created = service.create_render_job(
        user.id,
        prepared_create_request(db_session, service, user.id),
        tenant_id=DEFAULT_TENANT_ID,
    )
    job = db_session.get(db_models.RenderJob, created.id)
    scene = db_session.scalar(
        select(db_models.RenderScene).where(db_models.RenderScene.render_job_id == created.id)
    )
    assert job is not None and scene is not None
    job.status = RenderJobStatus.RENDERING.value
    job.updated_at = now - timedelta(minutes=45)
    scene.status = RenderSceneStatus.RENDERING.value
    scene.claim_token = "live-worker"
    scene.lease_expires_at = lease_expires_at
    db_session.commit()
    return created.id, scene.id


def test_expire_stale_jobs_skips_job_with_active_scene_lease(
    db_session: Session,
    user: db_models.User,
) -> None:
    service, _ = build_service(db_session)
    now = datetime(2026, 5, 18, 12, 0, tzinfo=UTC)
    # 场景租约未过期(+5min):即便 job 已 45 分钟没别的进展,也不得过期
    job_id, _ = _make_stale_rendering_job_with_scene(
        db_session, service, user, now, lease_expires_at=now + timedelta(minutes=5)
    )

    expired_count = service.expire_stale_jobs(now=now, expire_after_minutes=30)

    assert expired_count == 0
    assert db_session.get(db_models.RenderJob, job_id).status == RenderJobStatus.RENDERING.value


def test_expire_stale_jobs_expires_job_whose_scene_lease_lapsed(
    db_session: Session,
    user: db_models.User,
) -> None:
    service, _ = build_service(db_session)
    now = datetime(2026, 5, 18, 12, 0, tzinfo=UTC)
    # 租约已过期:不再护住 job(卡住的场景交给 watchdog reclaim,job 照常过期)
    job_id, _ = _make_stale_rendering_job_with_scene(
        db_session, service, user, now, lease_expires_at=now - timedelta(minutes=1)
    )

    expired_count = service.expire_stale_jobs(now=now, expire_after_minutes=30)

    assert expired_count == 1
    assert db_session.get(db_models.RenderJob, job_id).status == RenderJobStatus.EXPIRED.value


def test_create_render_job_reuses_existing_job_for_same_idempotency_key(
    db_session: Session,
    user: db_models.User,
) -> None:
    service, queue = build_service(db_session)

    first = service.create_render_job(
        user.id,
        prepared_create_request(db_session, service, user.id),
        tenant_id=DEFAULT_TENANT_ID,
        idempotency_key="create-job-key-001",
    )
    # 相同幂等键：建单前置幂等命中，直接返回已有 job（不会再校验 token）。
    second = service.create_render_job(
        user.id,
        create_request(),
        tenant_id=DEFAULT_TENANT_ID,
        idempotency_key="create-job-key-001",
    )
    render_job_count = db_session.scalar(select(func.count()).select_from(db_models.RenderJob))
    ledger_count = db_session.scalar(
        select(func.count()).select_from(db_models.DailyQuotaLedger)
    )

    assert second.id == first.id
    assert render_job_count == 1
    assert ledger_count == 1
    assert queue.enqueued_job_ids == [first.id]


def test_create_render_job_reuses_existing_snapshots(
    db_session: Session,
    user: db_models.User,
) -> None:
    FloorPlanService(
        db_session=db_session,
        adapter=MockKujialeAdapter(),
        cache=KujialeCache(db_session),
    ).create_snapshots("kjl-sz-sunshine-a2")
    service, _ = build_service(db_session)

    job = service.create_render_job(
        user.id,
        prepared_create_request(db_session, service, user.id),
        tenant_id=DEFAULT_TENANT_ID,
    )

    floorplan_count = db_session.scalar(
        select(func.count()).select_from(db_models.FloorPlanSnapshot)
    )
    structure_count = db_session.scalar(
        select(func.count()).select_from(db_models.StructureSnapshot)
    )

    assert floorplan_count == 1
    assert structure_count == 1
    assert job.floor_plan_snapshot is not None
    assert job.floor_plan_snapshot.source_plan_id == "kjl-sz-sunshine-a2"


def test_create_render_job_skips_snapshot_with_empty_rooms(
    db_session: Session,
    user: db_models.User,
) -> None:
    empty_fp = db_models.FloorPlanSnapshot(
        id="fp-empty",
        source_plan_id="kjl-sz-sunshine-a2",
        city="深圳",
        community_name="阳光花园",
        name="A2",
        area_square_meters=100,
        room_summary="3室",
        raw_snapshot_url="https://assets.test/raw.json",
    )
    empty_struct = db_models.StructureSnapshot(
        id="struct-empty",
        floor_plan_snapshot_id="fp-empty",
        rooms=[],
        walls=[],
        openings=[],
        element_mesh_summary=[],
        raw_snapshot_url="https://assets.test/mesh.json",
    )
    db_session.add_all([empty_fp, empty_struct])
    db_session.commit()

    service, _ = build_service(db_session)
    job = service.create_render_job(
        user.id,
        prepared_create_request(db_session, service, user.id),
        tenant_id=DEFAULT_TENANT_ID,
    )

    floorplan_count = db_session.scalar(
        select(func.count()).select_from(db_models.FloorPlanSnapshot)
    )
    assert floorplan_count == 2
    assert job.structure_snapshot is not None
    assert job.structure_snapshot.rooms


def test_get_render_job_returns_nested_assets_and_scene_counts(
    db_session: Session,
    user: db_models.User,
) -> None:
    service, _ = build_service(db_session)
    created = service.create_render_job(
        user.id,
        prepared_create_request(db_session, service, user.id),
        tenant_id=DEFAULT_TENANT_ID,
    )
    scenes = db_session.scalars(
        select(db_models.RenderScene).where(db_models.RenderScene.render_job_id == created.id)
    ).all()
    succeeded_scene = scenes[0]
    failed_scene = db_models.RenderScene(
        id="scene-failed-001",
        render_job_id=created.id,
        room_type="补充空间",
        status=RenderSceneStatus.FAILED.value,
        failure_reason="渲染供应商超时",
    )
    succeeded_scene.status = RenderSceneStatus.SUCCEEDED.value
    db_session.add(failed_scene)
    db_session.add(
        db_models.RenderAsset(
            id="asset-001",
            render_scene_id=succeeded_scene.id,
            image_url="https://example.test/render.jpg",
            width=1024,
            height=768,
            provider_request_id="provider-001",
        )
    )
    db_session.commit()

    job = service.get_render_job(user.id, created.id)

    assert job.id == created.id
    assert job.completed_scene_count == 1
    assert job.failed_scene_count == 1
    scene_by_id = {scene.id: scene for scene in job.scenes}
    assert scene_by_id[succeeded_scene.id].assets[0].image_url == "https://example.test/render.jpg"
    assert scene_by_id[failed_scene.id].failure_reason == "渲染供应商超时"


def test_create_render_job_rejects_when_quota_is_exceeded(
    db_session: Session,
    user: db_models.User,
) -> None:
    service, _ = build_service(db_session, daily_limit=0)

    with pytest.raises(QuotaExceededError):
        service.create_render_job(
            user.id,
            create_request(),
            tenant_id=DEFAULT_TENANT_ID,
        )

    render_job_count = db_session.scalar(select(func.count()).select_from(db_models.RenderJob))
    assert render_job_count == 0


def test_create_render_job_rejects_unavailable_style_template(
    db_session: Session,
    user: db_models.User,
) -> None:
    seed_default_style_templates(db_session)
    disabled_template = db_session.get(db_models.StyleTemplate, "style-modern-minimal")
    assert disabled_template is not None
    disabled_template.enabled = False
    db_session.commit()
    service, _ = build_service(db_session)

    with pytest.raises(StyleTemplateUnavailableError):
        service.create_render_job(
            user.id,
            create_request(),
            tenant_id=DEFAULT_TENANT_ID,
        )

    with pytest.raises(StyleTemplateUnavailableError):
        service.create_render_job(
            user.id,
            create_request(style_template_id="not-found"),
            tenant_id=DEFAULT_TENANT_ID,
        )


def test_create_render_job_raises_floorplan_not_found(
    db_session: Session,
    user: db_models.User,
) -> None:
    service, _ = build_service(db_session)

    with pytest.raises(FloorPlanNotFoundError):
        service.create_render_job(
            user.id,
            create_request(plan_id="not-found"),
            tenant_id=DEFAULT_TENANT_ID,
        )


def test_get_render_job_raises_not_found_for_unknown_or_other_user_job(
    db_session: Session,
    user: db_models.User,
) -> None:
    other_user = db_models.User(id="user-002", openid="mock-openid-002")
    db_session.add(other_user)
    db_session.commit()
    service, _ = build_service(db_session)
    created = service.create_render_job(
        user.id,
        prepared_create_request(db_session, service, user.id),
        tenant_id=DEFAULT_TENANT_ID,
    )

    with pytest.raises(RenderJobNotFoundError):
        service.get_render_job(user.id, "not-found")

    with pytest.raises(RenderJobNotFoundError):
        service.get_render_job(other_user.id, created.id)


def test_render_scene_accepts_structure_room_id() -> None:
    from app.db import models as db_models

    scene = db_models.RenderScene(
        id="s-1", render_job_id="j-1", room_type="客厅",
        structure_room_id="843", status="PENDING",
    )
    assert scene.structure_room_id == "843"


def test_create_render_job_stores_structure_room_id_from_mock(
    db_session: Session,
    user: db_models.User,
) -> None:
    service, _ = build_service(db_session)
    job = service.create_render_job(
        user.id,
        prepared_create_request(db_session, service, user.id),
        tenant_id=DEFAULT_TENANT_ID,
    )
    scenes = db_session.scalars(
        select(db_models.RenderScene).where(db_models.RenderScene.render_job_id == job.id)
    ).all()
    assert scenes
    assert all(s.structure_room_id == "843" for s in scenes)


def test_create_render_job_quota_exceeded_leaves_no_artifacts(
    db_session: Session,
    user: db_models.User,
) -> None:
    service, _ = build_service(db_session, daily_limit=1)
    service.create_render_job(
        user.id,
        prepared_create_request(db_session, service, user.id),
        tenant_id=DEFAULT_TENANT_ID,
    )

    with pytest.raises(QuotaExceededError):
        service.create_render_job(
            user.id,
            create_request(plan_id="kjl-sz-sunshine-b1"),
            tenant_id=DEFAULT_TENANT_ID,
        )

    job_count = db_session.scalar(select(func.count()).select_from(db_models.RenderJob))
    ledger_count = db_session.scalar(
        select(func.count()).select_from(db_models.DailyQuotaLedger)
    )
    assert job_count == 1
    assert ledger_count == 1


def test_create_render_job_rejects_semantically_empty_structure(
    db_session: Session,
    user: db_models.User,
) -> None:
    # rooms 非空(过 OPT1-2 原始层)但无可解析几何(OPT1-14 语义层拦截)
    floorplan = db_models.FloorPlanSnapshot(
        id="fp-degenerate",
        source_plan_id="kjl-sz-sunshine-a2",
        city="深圳",
        community_name="阳光花园",
        name="A2",
        area_square_meters=100,
        room_summary="3室",
    )
    structure = db_models.StructureSnapshot(
        id="struct-degenerate",
        floor_plan_snapshot_id="fp-degenerate",
        rooms=[{"roomId": "x", "name": "客厅"}],  # 无 roomContour → 构建后无有效房间
        walls=[],
        openings=[],
        element_mesh_summary=[],
    )
    db_session.add_all([floorplan, structure])
    db_session.commit()

    service, _ = build_service(db_session)

    with pytest.raises(StructureSemanticInvalidError):
        service.create_render_job(user.id, create_request(), tenant_id=DEFAULT_TENANT_ID)

    job_count = db_session.scalar(select(func.count()).select_from(db_models.RenderJob))
    ledger_count = db_session.scalar(
        select(func.count()).select_from(db_models.DailyQuotaLedger)
    )
    outbox_count = db_session.scalar(select(func.count()).select_from(OutboxEvent))
    assert job_count == 0
    assert ledger_count == 0
    assert outbox_count == 0


class FailingQueue:
    def __init__(self) -> None:
        self.enqueued_job_ids: list[str] = []

    def enqueue_render_job(self, job_id: str) -> None:
        raise ConnectionError("broker unavailable")


def test_create_render_job_enqueue_failure_leaves_outbox_pending(
    db_session: Session,
    user: db_models.User,
) -> None:
    floorplan_service = FloorPlanService(
        db_session=db_session,
        adapter=MockKujialeAdapter(),
        cache=KujialeCache(db_session),
    )
    queue = FailingQueue()
    service = RenderJobService(
        db_session=db_session,
        floorplan_service=floorplan_service,
        quota_service=QuotaService(db_session=db_session, daily_limit=2),
        queue=queue,
    )

    job = service.create_render_job(
        user.id,
        prepared_create_request(db_session, service, user.id),
        tenant_id=DEFAULT_TENANT_ID,
    )

    assert job.id is not None
    assert job.status == RenderJobStatus.QUEUED
    ledger_count = db_session.scalar(
        select(func.count()).select_from(db_models.DailyQuotaLedger)
    )
    assert ledger_count == 1
    outbox_event = db_session.scalar(
        select(OutboxEvent).where(OutboxEvent.aggregate_id == job.id)
    )
    assert outbox_event is not None
    assert outbox_event.status == "pending"
