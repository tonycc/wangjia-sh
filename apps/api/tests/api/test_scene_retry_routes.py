from collections.abc import Callable, Generator
from dataclasses import dataclass

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import Settings, get_settings
from app.db import models as db_models
from app.db.base import Base
from app.db.session import get_db_session
from app.domains.floorplans.service import FloorPlanService
from app.domains.quotas.service import QuotaService
from app.domains.rendering.router import get_render_job_service
from app.domains.rendering.schemas import RenderJobStatus, RenderSceneStatus
from app.domains.rendering.service import RenderJobService
from app.domains.users.router import get_wechat_client
from app.integrations.kujiale.mock import MockKujialeAdapter
from app.integrations.wechat.client import WechatLoginIdentity, WechatPhoneIdentity
from app.main import app


class FakeRenderJobQueue:
    def __init__(self) -> None:
        self.enqueued_job_ids: list[str] = []

    def enqueue_render_job(self, job_id: str) -> None:
        self.enqueued_job_ids.append(job_id)


class FakeWechatClient:
    def exchange_login_code(self, code: str) -> WechatLoginIdentity:
        return WechatLoginIdentity(openid=code)

    def exchange_phone_code(self, code: str) -> WechatPhoneIdentity:
        return WechatPhoneIdentity(phone="13800000000")


@dataclass
class SceneRetryApiContext:
    client: TestClient
    queue: FakeRenderJobQueue
    session_factory: Callable[[], Session]


@pytest.fixture
def context() -> Generator[SceneRetryApiContext, None, None]:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    queue = FakeRenderJobQueue()

    def override_db_session() -> Generator[Session, None, None]:
        session = session_factory()
        try:
            yield session
        finally:
            session.close()

    def override_render_job_service() -> Generator[RenderJobService, None, None]:
        session = session_factory()
        try:
            yield RenderJobService(
                db_session=session,
                floorplan_service=FloorPlanService(
                    db_session=session,
                    adapter=MockKujialeAdapter(),
                ),
                quota_service=QuotaService(db_session=session, daily_limit=3),
                queue=queue,
            )
        finally:
            session.close()

    app.dependency_overrides[get_db_session] = override_db_session
    app.dependency_overrides[get_settings] = lambda: Settings(
        admin_local_username="local-admin",
        admin_local_password="local-admin-password"
    )
    app.dependency_overrides[get_render_job_service] = override_render_job_service
    app.dependency_overrides[get_wechat_client] = lambda: FakeWechatClient()
    try:
        yield SceneRetryApiContext(
            client=TestClient(app),
            queue=queue,
            session_factory=session_factory,
        )
    finally:
        app.dependency_overrides.clear()


def login(client: TestClient) -> dict:
    response = client.post(
        "/api/v1/auth/wechat-login",
        json={"code": "wechat-openid-scene-retry-route-001"},
    )
    assert response.status_code == 200
    return response.json()


def user_auth_headers(session: dict) -> dict[str, str]:
    return {"Authorization": f"Bearer {session['session_token']}"}


def admin_auth_headers(client: TestClient) -> dict[str, str]:
    response = client.post(
        "/api/v1/admin/auth/login",
        json={"username": "local-admin", "password": "local-admin-password"},
    )
    assert response.status_code == 200
    return {"Authorization": f"Bearer {response.json()['session_token']}"}


def create_render_job(client: TestClient, session: dict) -> dict:
    response = client.post(
        "/api/v1/render-jobs",
        headers=user_auth_headers(session),
        json={
            "plan_id": "kjl-sz-sunshine-a2",
            "style_template_id": "style-modern-minimal",
        },
    )
    assert response.status_code == 201
    return response.json()


def mark_first_scene_failed(
    session_factory: Callable[[], Session],
    job_id: str,
) -> tuple[str, str]:
    session = session_factory()
    try:
        job = session.get(db_models.RenderJob, job_id)
        assert job is not None
        scenes = session.scalars(
            select(db_models.RenderScene)
            .where(db_models.RenderScene.render_job_id == job_id)
            .order_by(db_models.RenderScene.room_type)
        ).all()
        assert scenes
        failed_scene = scenes[0]
        pending_scene = db_models.RenderScene(
            id="scene-pending-for-retry-route",
            render_job_id=job_id,
            room_type="补充空间",
            status=RenderSceneStatus.PENDING.value,
        )
        failed_scene.status = RenderSceneStatus.FAILED.value
        failed_scene.failure_reason = "供应商超时"
        session.add(pending_scene)
        session.flush()
        job.status = RenderJobStatus.FAILED.value
        job.failure_summary = "1 个场景渲染失败"
        session.commit()
        return failed_scene.id, pending_scene.id
    finally:
        session.close()


def test_admin_render_jobs_list_returns_created_jobs(context: SceneRetryApiContext) -> None:
    session = login(context.client)
    created = create_render_job(context.client, session)

    response = context.client.get(
        "/api/v1/admin/render-jobs",
        headers=admin_auth_headers(context.client),
    )

    assert response.status_code == 200
    assert [job["id"] for job in response.json()] == [created["id"]]


def test_retry_failed_scene_route_resets_scene_and_enqueues_job(
    context: SceneRetryApiContext,
) -> None:
    session = login(context.client)
    created = create_render_job(context.client, session)
    failed_scene_id, _ = mark_first_scene_failed(context.session_factory, created["id"])

    response = context.client.post(
        f"/api/v1/admin/render-scenes/{failed_scene_id}/retry",
        headers=admin_auth_headers(context.client),
    )

    assert response.status_code == 200
    assert response.json() == {
        "scene_id": failed_scene_id,
        "status": RenderSceneStatus.PENDING,
        "retry_count": 1,
    }
    assert context.queue.enqueued_job_ids == [created["id"], created["id"]]


def test_retry_failed_scene_route_returns_404_or_409(
    context: SceneRetryApiContext,
) -> None:
    session = login(context.client)
    created = create_render_job(context.client, session)
    _, pending_scene_id = mark_first_scene_failed(context.session_factory, created["id"])

    unknown_response = context.client.post(
        "/api/v1/admin/render-scenes/not-found/retry",
        headers=admin_auth_headers(context.client),
    )
    non_failed_response = context.client.post(
        f"/api/v1/admin/render-scenes/{pending_scene_id}/retry",
        headers=admin_auth_headers(context.client),
    )

    assert unknown_response.status_code == 404
    assert non_failed_response.status_code == 409


def test_admin_render_jobs_list_requires_admin_token(context: SceneRetryApiContext) -> None:
    response = context.client.get("/api/v1/admin/render-jobs")

    assert response.status_code == 401


def test_retry_failed_scene_route_requires_admin_token(
    context: SceneRetryApiContext,
) -> None:
    response = context.client.post("/api/v1/admin/render-scenes/not-found/retry")

    assert response.status_code == 401
