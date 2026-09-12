from collections.abc import Callable, Generator
from dataclasses import dataclass

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core import secret_crypto
from app.core.config import Settings, get_settings
from app.core.tenancy import DEFAULT_TENANT_ID, TenantContext, get_default_tenant_context
from app.db import models as db_models
from app.db.base import Base
from app.db.session import get_db_session
from app.domains.ai_models.models import AiModelConfig
from app.domains.rendering.schemas import RenderJobStatus, RenderSceneStatus
from app.domains.users.router import get_wechat_client
from app.integrations.wechat.client import WechatLoginIdentity, WechatPhoneIdentity
from app.main import app
from app.workers import tasks as worker_tasks


@dataclass
class RenderJobRouteContext:
    client: TestClient
    enqueued_job_ids: list[str]
    restore_delay: Callable[[], None]
    session_factory: Callable[[], Session]
    tenant_context: dict[str, TenantContext]


class FakeWechatClient:
    def exchange_login_code(self, code: str) -> WechatLoginIdentity:
        return WechatLoginIdentity(openid=code)

    def exchange_phone_code(self, code: str) -> WechatPhoneIdentity:
        return WechatPhoneIdentity(phone="13800000000")


def build_render_job_route_context(
    settings: Settings | None = None,
    *,
    tenant_id: str = DEFAULT_TENANT_ID,
    seed_default_model: bool = True,
) -> RenderJobRouteContext:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    def override_db_session() -> Generator[Session, None, None]:
        session = session_factory()
        try:
            yield session
        finally:
            session.close()

    test_settings = settings or Settings(
        admin_local_password="local-admin-password",
        admin_local_username="local-admin",
        daily_free_quota=1,
    )
    tenant_context = {
        "value": TenantContext(tenant_id=tenant_id, tenant_name=f"Tenant {tenant_id}")
    }
    enqueued_job_ids: list[str] = []
    original_delay = worker_tasks.process_render_job.delay
    worker_tasks.process_render_job.delay = lambda job_id: enqueued_job_ids.append(job_id)

    if seed_default_model:
        seed = session_factory()
        seed.add(
            AiModelConfig(
                id=f"model-{tenant_id}",
                tenant_id=tenant_id,
                name=f"Default {tenant_id}",
                provider_preset="wanxiang",
                protocol="ali_multimodal",
                endpoint_mode="base_url",
                endpoint="https://api.example.com/v1",
                model_id="wan2.7-image-pro",
                api_key_ciphertext=secret_crypto.encrypt("route-key"),
                parameters_json={"quality": "low", "render_mode": "edit"},
                is_default=True,
                verification_status="passed",
            )
        )
        seed.commit()
        seed.close()

    from app.domains.styles.seed import seed_default_style_templates

    style_seed = session_factory()
    seed_default_style_templates(style_seed)
    style_seed.commit()
    style_seed.close()

    app.dependency_overrides[get_db_session] = override_db_session
    app.dependency_overrides[get_settings] = lambda: test_settings
    app.dependency_overrides[get_default_tenant_context] = lambda: tenant_context["value"]
    app.dependency_overrides[get_wechat_client] = lambda: FakeWechatClient()
    return RenderJobRouteContext(
        client=TestClient(app),
        enqueued_job_ids=enqueued_job_ids,
        restore_delay=lambda: setattr(worker_tasks.process_render_job, "delay", original_delay),
        session_factory=session_factory,
        tenant_context=tenant_context,
    )


@pytest.fixture
def client() -> Generator[TestClient, None, None]:
    context = build_render_job_route_context()
    try:
        yield context.client
    finally:
        context.restore_delay()
        app.dependency_overrides.clear()

def login(client: TestClient) -> dict:
    response = client.post(
        "/api/v1/auth/wechat-login",
        json={"code": "wechat-openid-render-001"},
    )
    assert response.status_code == 200
    return response.json()


def user_auth_headers(session: dict) -> dict[str, str]:
    return {"Authorization": f"Bearer {session['session_token']}"}



def login_with_openid(client: TestClient, openid: str) -> dict:
    response = client.post(
        "/api/v1/auth/wechat-login",
        json={"code": openid},
    )
    assert response.status_code == 200
    return response.json()


def user_camera_payload() -> dict:
    return {
        "structure_room_ids": ["843"],
        "room_cameras": [
            {
                "room_id": "843",
                "eye_x_mm": -17800,
                "eye_y_mm": -1700,
                "target_x_mm": -14500,
                "target_y_mm": 500,
                "eye_height_mm": 1600,
                "target_height_mm": 1000,
                "fov_horizontal_deg": 65,
            }
        ],
    }


def prepare_render_binding(
    client: TestClient,
    session: dict,
    plan_id: str = "kjl-sz-sunshine-a2",
    style_template_id: str = "style-modern-minimal",
) -> tuple[str, str]:
    """建结构快照并 prepare，返回 (structure_snapshot_id, binding_preparation_token)。"""
    snap = client.post(
        f"/api/v1/floorplans/{plan_id}/snapshots",
        headers=user_auth_headers(session),
    )
    assert snap.status_code in (200, 201), snap.text
    structure_snapshot_id = snap.json()["structure_snapshot"]["id"]
    prepare = client.post(
        f"/api/v1/structure-snapshots/{structure_snapshot_id}/render-bindings/prepare",
        headers=user_auth_headers(session),
        json={"style_template_id": style_template_id},
    )
    assert prepare.status_code == 201, prepare.text
    return structure_snapshot_id, prepare.json()["binding_preparation_token"]


def create_render_job(
    client: TestClient,
    session: dict,
    plan_id: str = "kjl-sz-sunshine-a2",
) -> dict:
    structure_snapshot_id, token = prepare_render_binding(client, session, plan_id=plan_id)
    response = client.post(
        "/api/v1/render-jobs",
        headers=user_auth_headers(session),
        json={
            "plan_id": plan_id,
            "style_template_id": "style-modern-minimal",
            "structure_snapshot_id": structure_snapshot_id,
            "binding_preparation_token": token,
            **user_camera_payload(),
        },
    )
    assert response.status_code == 201, response.text
    return response.json()


def test_create_render_job_route_returns_initial_job_and_consumes_quota(
    client: TestClient,
) -> None:
    session = login(client)

    payload = create_render_job(client, session)
    quota_response = client.get(
        "/api/v1/quotas/me/today",
        headers=user_auth_headers(session),
    )

    assert payload["user_id"] == session["user_id"]
    assert payload["status"] == RenderJobStatus.QUEUED
    assert payload["floor_plan_snapshot"]["source_plan_id"] == "kjl-sz-sunshine-a2"
    assert payload["structure_snapshot"]["rooms"]
    assert payload["style_template"]["code"] == "modern_minimal"
    assert [scene["room_type"] for scene in payload["scenes"]] == ["未命名"]
    assert [scene["status"] for scene in payload["scenes"]] == [
        RenderSceneStatus.PENDING,
    ]
    assert payload["completed_scene_count"] == 0
    assert payload["failed_scene_count"] == 0
    assert quota_response.status_code == 200
    assert quota_response.json()["remaining"] == 0


def test_create_render_job_route_rejects_semantically_empty_structure() -> None:
    context = build_render_job_route_context()
    try:
        session = login(context.client)
        with context.session_factory() as db:
            # rooms 非空(过 OPT1-2)但无可解析几何 → OPT1-14 语义闸拦截为 422
            db.add(
                db_models.FloorPlanSnapshot(
                    id="fp-bad", source_plan_id="plan-bad", city="深圳",
                    community_name="c", name="n", area_square_meters=100, room_summary="3室",
                )
            )
            db.add(
                db_models.StructureSnapshot(
                    id="struct-bad", floor_plan_snapshot_id="fp-bad",
                    rooms=[{"roomId": "x", "name": "客厅"}],
                    walls=[], openings=[], element_mesh_summary=[],
                )
            )
            db.commit()

        response = context.client.post(
            "/api/v1/render-jobs",
            headers=user_auth_headers(session),
            json={
                "plan_id": "plan-bad",
                "style_template_id": "style-modern-minimal",
                # 结构语义闸在 token 校验之前触发，占位 token 即可。
                "structure_snapshot_id": "struct-bad",
                "binding_preparation_token": "unused-placeholder",
                **user_camera_payload(),
            },
        )

        assert response.status_code == 422
        with context.session_factory() as db:
            assert db.scalar(select(func.count()).select_from(db_models.RenderJob)) == 0
    finally:
        context.restore_delay()
        app.dependency_overrides.clear()


def test_create_render_job_route_persists_default_tenant_context() -> None:
    context = build_render_job_route_context()
    try:
        session = login(context.client)
        payload = create_render_job(context.client, session)
        with context.session_factory() as db:
            persisted_job = db.get(db_models.RenderJob, payload["id"])
            assert persisted_job is not None
            assert persisted_job.tenant_id == DEFAULT_TENANT_ID
    finally:
        context.restore_delay()
        app.dependency_overrides.clear()


def test_create_render_job_returns_503_without_default_ai_model() -> None:
    context = build_render_job_route_context(
        tenant_id="tenant-render-missing",
        seed_default_model=False,
    )
    try:
        session = login(context.client)
        structure_snapshot_id, token = prepare_render_binding(context.client, session)
        response = context.client.post(
            "/api/v1/render-jobs",
            headers=user_auth_headers(session),
            json={
                "plan_id": "kjl-sz-sunshine-a2",
                "style_template_id": "style-modern-minimal",
                "structure_snapshot_id": structure_snapshot_id,
                "binding_preparation_token": token,
                **user_camera_payload(),
            },
        )
        quota_response = context.client.get(
            "/api/v1/quotas/me/today",
            headers=user_auth_headers(session),
        )
        with context.session_factory() as db:
            job_count = db.query(db_models.RenderJob).count()
    finally:
        context.restore_delay()
        app.dependency_overrides.clear()

    assert response.status_code == 503
    assert response.json()["detail"] == "尚未配置默认 AI 模型"
    assert quota_response.status_code == 200
    assert quota_response.json()["used"] == 0
    assert context.enqueued_job_ids == []
    assert job_count == 0


def test_create_render_job_route_uses_room_name_overrides(
    client: TestClient,
) -> None:
    session = login_with_openid(client, "wechat-openid-render-room-name-001")

    structure_snapshot_id, token = prepare_render_binding(client, session)
    response = client.post(
        "/api/v1/render-jobs",
        headers=user_auth_headers(session),
        json={
            "plan_id": "kjl-sz-sunshine-a2",
            "style_template_id": "style-modern-minimal",
            "structure_snapshot_id": structure_snapshot_id,
            "binding_preparation_token": token,
            **user_camera_payload(),
            "room_name_overrides": [
                {
                    "room_id": "843",
                    "name": "客餐厅",
                }
            ],
        },
    )

    assert response.status_code == 201
    assert [scene["room_type"] for scene in response.json()["scenes"]] == ["客餐厅"]


def test_create_render_job_route_enqueues_celery_task_when_configured(
) -> None:
    context = build_render_job_route_context(
        settings=Settings(
            admin_local_password="local-admin-password",
            admin_local_username="local-admin",
            render_job_queue_backend="celery",
        ),
    )

    try:
        session = login(context.client)
        payload = create_render_job(context.client, session)
    finally:
        context.restore_delay()
        app.dependency_overrides.clear()

    assert context.enqueued_job_ids == [payload["id"]]


def test_create_render_job_route_is_idempotent_with_idempotency_key(
    client: TestClient,
) -> None:
    session = login(client)
    headers = {
        **user_auth_headers(session),
        "Idempotency-Key": "miniapp-create-job-001",
    }

    structure_snapshot_id, token = prepare_render_binding(client, session)
    payload = {
        "plan_id": "kjl-sz-sunshine-a2",
        "style_template_id": "style-modern-minimal",
        "structure_snapshot_id": structure_snapshot_id,
        "binding_preparation_token": token,
        **user_camera_payload(),
    }
    first_response = client.post(
        "/api/v1/render-jobs",
        headers=headers,
        json=payload,
    )
    second_response = client.post(
        "/api/v1/render-jobs",
        headers=headers,
        json=payload,
    )
    quota_response = client.get(
        "/api/v1/quotas/me/today",
        headers=user_auth_headers(session),
    )

    assert first_response.status_code == 201
    assert second_response.status_code == 201
    assert second_response.json()["id"] == first_response.json()["id"]
    assert quota_response.json()["used"] == 1


def test_get_render_job_route_returns_created_job_for_owner(
    client: TestClient,
) -> None:
    session = login(client)
    created = create_render_job(client, session)

    response = client.get(
        f"/api/v1/render-jobs/{created['id']}",
        headers=user_auth_headers(session),
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["id"] == created["id"]
    assert payload["user_id"] == session["user_id"]
    assert payload["status"] == RenderJobStatus.QUEUED


def test_render_job_routes_require_wechat_session(client: TestClient) -> None:
    create_response = client.post(
        "/api/v1/render-jobs",
        json={
            "plan_id": "kjl-sz-sunshine-a2",
            "style_template_id": "style-modern-minimal",
            "binding_preparation_token": "unused-placeholder",
            **user_camera_payload(),
        },
    )
    get_response = client.get("/api/v1/render-jobs/not-found")

    assert create_response.status_code == 401
    assert get_response.status_code == 401


def test_render_job_routes_reject_forged_user_header(client: TestClient) -> None:
    session = login(client)

    response = client.post(
        "/api/v1/render-jobs",
        headers={"X-Mock-User-Id": session["user_id"]},
        json={
            "plan_id": "kjl-sz-sunshine-a2",
            "style_template_id": "style-modern-minimal",
            "binding_preparation_token": "unused-placeholder",
            **user_camera_payload(),
        },
    )

    assert response.status_code == 401


def test_get_render_job_route_returns_404_for_unknown_job(client: TestClient) -> None:
    session = login(client)

    response = client.get(
        "/api/v1/render-jobs/not-found",
        headers=user_auth_headers(session),
    )

    assert response.status_code == 404


def test_create_render_job_route_returns_404_for_unknown_plan(
    client: TestClient,
) -> None:
    session = login(client)

    response = client.post(
        "/api/v1/render-jobs",
        headers=user_auth_headers(session),
        json={
            "plan_id": "not-found",
            "style_template_id": "style-modern-minimal",
            "binding_preparation_token": "unused-placeholder",
            **user_camera_payload(),
        },
    )

    assert response.status_code == 404


def test_create_render_job_route_binds_structure_snapshot_id(
    client: TestClient,
) -> None:
    session = login_with_openid(client, "wechat-openid-render-snapshot-001")
    snapshot_response = client.post(
        "/api/v1/floorplans/kjl-sz-sunshine-a2/snapshots",
        headers=user_auth_headers(session),
        json={},
    )
    assert snapshot_response.status_code == 200
    structure_snapshot_id = snapshot_response.json()["structure_snapshot"]["id"]
    # 相同内容再次请求会幂等复用；create 仍必须绑定客户端明确传入的快照 ID。
    repeated_snapshot_response = client.post(
        "/api/v1/floorplans/kjl-sz-sunshine-a2/snapshots",
        headers=user_auth_headers(session),
        json={},
    )
    assert repeated_snapshot_response.status_code == 200
    assert (
        repeated_snapshot_response.json()["structure_snapshot"]["id"]
        == structure_snapshot_id
    )

    # 用该明确快照 prepare,token 与 snapshot 身份绑定。
    prepare = client.post(
        f"/api/v1/structure-snapshots/{structure_snapshot_id}/render-bindings/prepare",
        headers=user_auth_headers(session),
        json={"style_template_id": "style-modern-minimal"},
    )
    assert prepare.status_code == 201, prepare.text
    response = client.post(
        "/api/v1/render-jobs",
        headers=user_auth_headers(session),
        json={
            "plan_id": "kjl-sz-sunshine-a2",
            "style_template_id": "style-modern-minimal",
            **user_camera_payload(),
            "structure_snapshot_id": structure_snapshot_id,
            "binding_preparation_token": prepare.json()["binding_preparation_token"],
            "structure_room_ids": ["843"],
        },
    )

    assert response.status_code == 201
    assert response.json()["structure_snapshot"]["id"] == structure_snapshot_id


def test_retry_and_quota_reversal_routes_for_failed_job() -> None:
    context = build_render_job_route_context(
        Settings(
            admin_local_password="local-admin-password",
            admin_local_username="local-admin",
            daily_free_quota=2,
        )
    )
    try:
        session = login_with_openid(
            context.client, "wechat-openid-render-retry-route-001"
        )
        job = create_render_job(context.client, session)
        scene_id = job["scenes"][0]["id"]
        with context.session_factory() as db:
            scene = db.get(db_models.RenderScene, scene_id)
            assert scene is not None
            scene.status = RenderSceneStatus.FAILED.value
            scene.failure_origin = "provider"
            render_job = db.get(db_models.RenderJob, job["id"])
            assert render_job is not None
            render_job.status = RenderJobStatus.FAILED.value
            db.commit()

        retry_response = context.client.post(
            f"/api/v1/render-jobs/{job['id']}/scenes/{scene_id}/retry",
            headers=user_auth_headers(session),
        )
        assert retry_response.status_code == 200
        assert retry_response.json()["status"] == RenderJobStatus.RENDERING
        assert retry_response.json()["scenes"][0]["status"] == RenderSceneStatus.PENDING
        assert job["id"] in context.enqueued_job_ids

        with context.session_factory() as db:
            scene = db.get(db_models.RenderScene, scene_id)
            assert scene is not None
            scene.status = RenderSceneStatus.FAILED.value
            scene.failure_origin = "provider"
            scene.retry_count = 3
            render_job = db.get(db_models.RenderJob, job["id"])
            assert render_job is not None
            render_job.status = RenderJobStatus.FAILED.value
            db.commit()

        limited = context.client.post(
            f"/api/v1/render-jobs/{job['id']}/scenes/{scene_id}/retry",
            headers=user_auth_headers(session),
        )
        assert limited.status_code == 409

        reversal = context.client.post(
            f"/api/v1/render-jobs/{job['id']}/quota-reversal",
            headers=user_auth_headers(session),
        )
        assert reversal.status_code == 200
        assert reversal.json()["used"] == 0
        assert reversal.json()["remaining"] == reversal.json()["daily_limit"]
    finally:
        context.restore_delay()
        app.dependency_overrides.clear()


def test_create_render_job_route_returns_409_when_quota_exceeded() -> None:
    context = build_render_job_route_context(Settings(daily_free_quota=1))
    try:
        session = login(context.client)
        create_render_job(context.client, session)

        response = context.client.post(
            "/api/v1/render-jobs",
            headers=user_auth_headers(session),
            json={
                "plan_id": "kjl-sz-sunshine-a2",
                "style_template_id": "style-modern-minimal",
                # 配额闸在 token 校验之前触发，占位 token 即可。
                "binding_preparation_token": "unused-placeholder",
                **user_camera_payload(),
            },
        )
    finally:
        context.restore_delay()
        app.dependency_overrides.clear()

    assert response.status_code == 409
    assert response.json()["detail"] == "今日免费生成次数已用完，请明天再试。"


def test_create_render_job_route_respects_admin_daily_free_quota() -> None:
    context = build_render_job_route_context()
    seed = context.session_factory()
    seed.add(
        db_models.AdminConfig(
            id="cfg-quota",
            tenant_id=DEFAULT_TENANT_ID,
            key="quota",
            value_json={"daily_free_quota": 2},
        )
    )
    seed.commit()
    seed.close()
    try:
        session = login(context.client)
        first_job = create_render_job(context.client, session, plan_id="kjl-sz-sunshine-a2")
        second_job = create_render_job(context.client, session, plan_id="kjl-sz-sunshine-b1")
        quota_response = context.client.get(
            "/api/v1/quotas/me/today",
            headers=user_auth_headers(session),
        )
    finally:
        context.restore_delay()
        app.dependency_overrides.clear()

    assert first_job["id"] != second_job["id"]
    assert quota_response.status_code == 200
    assert quota_response.json() == {"daily_limit": 2, "used": 2, "remaining": 0}


def test_create_render_job_route_maps_client_freeze_error_to_422(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.domains.scenes.freezing import SceneSpecFreezeError

    context = build_render_job_route_context()
    monkeypatch.setattr(
        "app.domains.rendering.service.freeze_job_scenes",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(
            SceneSpecFreezeError("target_room_missing", "room missing")
        ),
    )
    try:
        session = login(context.client)
        structure_snapshot_id, token = prepare_render_binding(context.client, session)
        response = context.client.post(
            "/api/v1/render-jobs",
            headers=user_auth_headers(session),
            json={
                "plan_id": "kjl-sz-sunshine-a2",
                "style_template_id": "style-modern-minimal",
                "structure_snapshot_id": structure_snapshot_id,
                "binding_preparation_token": token,
                **user_camera_payload(),
            },
        )
        assert response.status_code == 422
        with context.session_factory() as db:
            assert db.scalar(select(func.count()).select_from(db_models.RenderJob)) == 0
    finally:
        context.restore_delay()
        app.dependency_overrides.clear()


def test_create_render_job_route_rejects_real_camera_obstacle_without_side_effects() -> None:
    """真实冻结避障失败返回 422 和原因，并在建单、配额、排队之前整单回滚。"""
    from app.domains.outbox.models import OutboxEvent

    context = build_render_job_route_context()
    try:
        session = login(context.client)
        structure_snapshot_id, token = prepare_render_binding(context.client, session)
        camera_payload = user_camera_payload()
        # 眼位仍在 mock 房间内，但距左侧实体墙只有约 58mm。
        camera_payload["room_cameras"][0]["eye_x_mm"] = -18300
        response = context.client.post(
            "/api/v1/render-jobs",
            headers=user_auth_headers(session),
            json={
                "plan_id": "kjl-sz-sunshine-a2",
                "style_template_id": "style-modern-minimal",
                "structure_snapshot_id": structure_snapshot_id,
                "binding_preparation_token": token,
                **camera_payload,
            },
        )

        assert response.status_code == 422, response.text
        detail = response.json()["detail"]
        assert detail["code"] == "input_camera_invalid"
        assert "相机眼位与家具或结构件重叠" in detail["message"]
        quota_response = context.client.get(
            "/api/v1/quotas/me/today", headers=user_auth_headers(session),
        )
        assert quota_response.status_code == 200
        assert quota_response.json() == {"daily_limit": 1, "used": 0, "remaining": 1}
        with context.session_factory() as db:
            for model in (
                db_models.RenderJob,
                db_models.RenderScene,
                db_models.SceneSpecSnapshot,
                db_models.DailyQuotaLedger,
                OutboxEvent,
            ):
                assert db.scalar(select(func.count()).select_from(model)) == 0
        assert context.enqueued_job_ids == []
    finally:
        context.restore_delay()
        app.dependency_overrides.clear()


def test_create_render_job_route_maps_build_failed_freeze_error_to_500(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.domains.scenes.freezing import SceneSpecFreezeError

    context = build_render_job_route_context()
    monkeypatch.setattr(
        "app.domains.rendering.service.freeze_job_scenes",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(
            SceneSpecFreezeError("scene_spec_build_failed", "unexpected solver crash")
        ),
    )
    try:
        session = login(context.client)
        structure_snapshot_id, token = prepare_render_binding(context.client, session)
        response = context.client.post(
            "/api/v1/render-jobs",
            headers=user_auth_headers(session),
            json={
                "plan_id": "kjl-sz-sunshine-a2",
                "style_template_id": "style-modern-minimal",
                "structure_snapshot_id": structure_snapshot_id,
                "binding_preparation_token": token,
                **user_camera_payload(),
            },
        )
        assert response.status_code == 500
        with context.session_factory() as db:
            assert db.scalar(select(func.count()).select_from(db_models.RenderJob)) == 0
    finally:
        context.restore_delay()
        app.dependency_overrides.clear()


def test_create_render_job_route_exposes_layout_solver_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.domains.scenes.freezing import SceneSpecFreezeError

    context = build_render_job_route_context()
    monkeypatch.setattr(
        "app.domains.rendering.service.freeze_job_scenes",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(
            SceneSpecFreezeError(
                "LAYOUT_SOLVER_TIMEOUT",
                "家具布局计算超时，请稍后重试",
                room_id="room-1",
                retryable=True,
            )
        ),
    )
    try:
        session = login(context.client)
        structure_snapshot_id, token = prepare_render_binding(context.client, session)
        response = context.client.post(
            "/api/v1/render-jobs",
            headers=user_auth_headers(session),
            json={
                "plan_id": "kjl-sz-sunshine-a2",
                "style_template_id": "style-modern-minimal",
                "structure_snapshot_id": structure_snapshot_id,
                "binding_preparation_token": token,
                **user_camera_payload(),
            },
        )
        assert response.status_code == 503
        assert response.json()["detail"] == {
            "code": "LAYOUT_SOLVER_TIMEOUT",
            "message": "家具布局计算超时，请稍后重试",
            "room_id": "room-1",
            "retryable": True,
        }
        with context.session_factory() as db:
            assert db.scalar(select(func.count()).select_from(db_models.RenderJob)) == 0
    finally:
        context.restore_delay()
        app.dependency_overrides.clear()
