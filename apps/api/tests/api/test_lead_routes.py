from collections.abc import Callable, Generator
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import Settings, get_settings
from app.core.tenancy import DEFAULT_TENANT_ID
from app.db import models as db_models
from app.db.base import Base
from app.db.session import get_db_session
from app.domains.users.router import get_wechat_client
from app.integrations.wechat.client import WechatLoginIdentity, WechatPhoneIdentity
from app.main import app
from app.workers import tasks as worker_tasks
from tests.helpers.ai_models import seed_default_ai_model


class FakeWechatClient:
    def exchange_login_code(self, code: str) -> WechatLoginIdentity:
        return WechatLoginIdentity(openid=code)

    def exchange_phone_code(self, code: str) -> WechatPhoneIdentity:
        return WechatPhoneIdentity(phone="13800000000")


@pytest.fixture
def session_factory() -> Callable[[], Session]:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine, autoflush=False, autocommit=False)


@pytest.fixture
def client(
    session_factory: Callable[[], Session],
) -> Generator[TestClient, None, None]:
    def override_db_session() -> Generator[Session, None, None]:
        session = session_factory()
        try:
            yield session
        finally:
            session.close()

    seed_session = session_factory()
    seed_default_ai_model(seed_session)
    seed_session.close()

    original_delay = worker_tasks.process_render_job.delay
    worker_tasks.process_render_job.delay = lambda job_id: None
    app.dependency_overrides[get_db_session] = override_db_session
    app.dependency_overrides[get_settings] = lambda: Settings(
        admin_local_username="local-admin",
        admin_local_password="local-admin-password"
    )
    app.dependency_overrides[get_wechat_client] = lambda: FakeWechatClient()
    try:
        yield TestClient(app)
    finally:
        worker_tasks.process_render_job.delay = original_delay
        app.dependency_overrides.clear()


def login(client: TestClient, openid: str = "wechat-openid-lead-route-001") -> dict:
    response = client.post(
        "/api/v1/auth/wechat-login",
        json={"code": openid},
    )
    assert response.status_code == 200
    return response.json()


def user_auth_headers(session: dict) -> dict[str, str]:
    return {"Authorization": f"Bearer {session['session_token']}"}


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


def submit_lead(client: TestClient, session: dict, job_id: str) -> dict:
    response = client.post(
        f"/api/v1/render-jobs/{job_id}/leads",
        headers=user_auth_headers(session),
        json={
            "phone": "13800000000",
            "contact_name": "王先生",
            "city": "深圳",
            "note": "希望周末联系",
        },
    )
    assert response.status_code == 201
    return response.json()


def test_create_lead_route_persists_links(
    client: TestClient,
) -> None:
    session = login(client)
    job = create_render_job(client, session)

    lead = submit_lead(client, session, job["id"])

    assert lead["user_id"] == session["user_id"]
    assert lead["render_job_id"] == job["id"]
    assert lead["plan_snapshot_id"] == job["floor_plan_snapshot"]["id"]
    assert lead["style_template_id"] == job["style_template"]["id"]
    assert lead["phone"] == "138****0000"
    assert lead["contact_name"] == "王先生"
    assert lead["city"] == "深圳"
    assert lead["note"] == "希望周末联系"
    assert lead["status"] == "new"


def test_create_lead_route_is_idempotent_for_same_user_and_job(
    client: TestClient,
) -> None:
    session = login(client)
    job = create_render_job(client, session)

    first_lead = submit_lead(client, session, job["id"])
    second_lead = submit_lead(client, session, job["id"])

    assert first_lead["duplicated"] is False
    assert second_lead["duplicated"] is True
    assert second_lead["id"] == first_lead["id"]


def test_create_lead_route_requires_wechat_session(client: TestClient) -> None:
    response = client.post(
        "/api/v1/render-jobs/not-found/leads",
        json={
            "phone": "13800000000",
            "contact_name": "王先生",
            "city": "深圳",
            "note": "希望周末联系",
        },
    )

    assert response.status_code == 401


def test_create_lead_route_rejects_forged_user_header(client: TestClient) -> None:
    session = login(client)

    response = client.post(
        "/api/v1/render-jobs/not-found/leads",
        headers={"X-Mock-User-Id": session["user_id"]},
        json={
            "phone": "13800000000",
            "contact_name": "王先生",
            "city": "深圳",
            "note": "希望周末联系",
        },
    )

    assert response.status_code == 401


def seed_feature_flags(session_factory: Callable[[], Session], **flags: bool) -> None:
    with session_factory() as session:
        session.add(
            db_models.AdminConfig(
                id=str(uuid4()),
                tenant_id=DEFAULT_TENANT_ID,
                key="feature_flags",
                value_json=flags,
            )
        )
        session.commit()


def test_create_lead_route_blocked_when_consult_lead_disabled(
    client: TestClient,
    session_factory: Callable[[], Session],
) -> None:
    seed_feature_flags(session_factory, consult_lead_enabled=False)
    session = login(client)
    job = create_render_job(client, session)

    response = client.post(
        f"/api/v1/render-jobs/{job['id']}/leads",
        headers=user_auth_headers(session),
        json={
            "phone": "13800000000",
            "contact_name": "王先生",
            "city": "深圳",
            "note": None,
        },
    )

    assert response.status_code == 403


def test_create_lead_route_returns_404_for_unknown_or_other_user_job(
    client: TestClient,
) -> None:
    session = login(client)
    other_session = login(client, openid="wechat-openid-lead-route-002")
    job = create_render_job(client, session)

    unknown_response = client.post(
        "/api/v1/render-jobs/not-found/leads",
        headers=user_auth_headers(session),
        json={
            "phone": "13800000000",
            "contact_name": "王先生",
            "city": "深圳",
            "note": None,
        },
    )
    other_user_response = client.post(
        f"/api/v1/render-jobs/{job['id']}/leads",
        headers=user_auth_headers(other_session),
        json={
            "phone": "13800000000",
            "contact_name": "王先生",
            "city": "深圳",
            "note": None,
        },
    )

    assert unknown_response.status_code == 404
    assert other_user_response.status_code == 404
