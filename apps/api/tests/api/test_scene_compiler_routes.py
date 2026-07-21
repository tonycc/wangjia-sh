"""Preview artifact API：flag、鉴权、幂等与主链隔离。"""

from __future__ import annotations

from collections.abc import Generator
from dataclasses import dataclass

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import Settings, get_settings
from app.core.storage import StorageDownload, StorageObject, StorageObjectNotFoundError
from app.core.tenancy import DEFAULT_TENANT_ID, TenantContext, get_default_tenant_context
from app.db import models as db_models
from app.db.base import Base
from app.db.session import get_db_session
from app.domains.users.router import get_wechat_client
from app.main import app
from tests.api.test_render_job_routes import FakeWechatClient
from tests.domains.test_render_job_creation import create_request
from tests.helpers.ai_models import seed_default_ai_model


class _BytesBody:
    def __init__(self, data: bytes) -> None:
        self._data = data

    def iter_chunks(self, chunk_size: int = 65536):
        for offset in range(0, len(self._data), chunk_size):
            yield self._data[offset : offset + chunk_size]

    def close(self) -> None:
        return None


class RecordingStorage:
    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}

    def put_bytes(self, path: str, content_type: str, data: bytes) -> StorageObject:
        self.objects[path] = data
        return StorageObject(
            path=path,
            url=f"https://signed.example/{path}",
            content_type=content_type,
            size_bytes=len(data),
        )

    def open_object(self, path: str) -> StorageDownload:
        data = self.objects.get(path)
        if data is None:
            raise StorageObjectNotFoundError(path)
        return StorageDownload(
            body=_BytesBody(data),
            content_type="application/octet-stream",
            content_length=len(data),
        )

    def signed_url(self, path: str, expires_seconds: int) -> str:
        return f"https://signed.example/{path}?e={expires_seconds}"


@dataclass
class Ctx:
    client: TestClient
    session_factory: sessionmaker[Session]
    storage: RecordingStorage


@pytest.fixture
def ctx(monkeypatch: pytest.MonkeyPatch) -> Generator[Ctx, None, None]:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    storage = RecordingStorage()

    def override_db() -> Generator[Session, None, None]:
        session = session_factory()
        try:
            yield session
        finally:
            session.close()

    settings = Settings(scene_compiler_preview_shadow_enabled=True)
    get_settings.cache_clear()
    app.dependency_overrides[get_db_session] = override_db
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_wechat_client] = lambda: FakeWechatClient()
    app.dependency_overrides[get_default_tenant_context] = lambda: TenantContext(
        tenant_id=DEFAULT_TENANT_ID,
        tenant_name="系统默认租户",
    )
    monkeypatch.setattr(
        "app.domains.scene_compiler.router.build_storage",
        lambda _settings: storage,
    )
    monkeypatch.setattr(
        "app.domains.scene_compiler.router.get_effective_config",
        lambda _db, tenant_id=DEFAULT_TENANT_ID: settings,
    )
    monkeypatch.setattr(
        "app.core.runtime_config.get_effective_config",
        lambda _db, tenant_id=DEFAULT_TENANT_ID: settings,
    )

    with session_factory() as session:
        seed_default_ai_model(session)

    client = TestClient(app)
    try:
        yield Ctx(client=client, session_factory=session_factory, storage=storage)
    finally:
        app.dependency_overrides.clear()


def _login(client: TestClient) -> str:
    response = client.post("/api/v1/auth/wechat-login", json={"code": "openid-compiler"})
    assert response.status_code == 200
    return response.json()["session_token"]


def test_preview_artifact_hidden_when_flag_off(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    def override_db() -> Generator[Session, None, None]:
        session = session_factory()
        try:
            yield session
        finally:
            session.close()

    settings = Settings(scene_compiler_preview_shadow_enabled=False)
    get_settings.cache_clear()
    app.dependency_overrides[get_db_session] = override_db
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_wechat_client] = lambda: FakeWechatClient()
    monkeypatch.setattr(
        "app.domains.scene_compiler.router.get_effective_config",
        lambda _db, tenant_id=DEFAULT_TENANT_ID: settings,
    )
    client = TestClient(app)
    token = _login(client)
    response = client.put(
        "/api/v1/render-jobs/job/scenes/scene/preview-artifact",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert response.status_code == 404
    app.dependency_overrides.clear()


def test_preview_artifact_idempotent_and_does_not_touch_job_status(ctx: Ctx) -> None:
    token = _login(ctx.client)
    create = ctx.client.post(
        "/api/v1/render-jobs",
        headers={"Authorization": f"Bearer {token}"},
        json=create_request().model_dump(),
    )
    assert create.status_code == 201, create.text
    job = create.json()
    scene_id = job["scenes"][0]["id"]
    job_id = job["id"]

    with ctx.session_factory() as session:
        before = session.get(db_models.RenderJob, job_id)
        assert before is not None
        status_before = before.status
        scene_before = session.get(db_models.RenderScene, scene_id)
        assert scene_before is not None
        retry_before = scene_before.retry_count

    first = ctx.client.put(
        f"/api/v1/render-jobs/{job_id}/scenes/{scene_id}/preview-artifact",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert first.status_code == 200, first.text
    body = first.json()
    assert body["reused"] is False
    assert body["glb_url"].startswith("https://signed.example/")
    assert "signed" not in body["manifest"]
    assert body["manifest"]["compiler_version"]

    second = ctx.client.put(
        f"/api/v1/render-jobs/{job_id}/scenes/{scene_id}/preview-artifact",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert second.status_code == 200
    assert second.json()["reused"] is True
    assert second.json()["artifact_id"] == body["artifact_id"]

    with ctx.session_factory() as session:
        after = session.get(db_models.RenderJob, job_id)
        assert after is not None
        assert after.status == status_before
        scene_after = session.get(db_models.RenderScene, scene_id)
        assert scene_after is not None
        assert scene_after.retry_count == retry_before
        assert session.scalar(select(db_models.RenderAttempt)) is None


def test_preview_artifact_rejects_other_users_job(ctx: Ctx) -> None:
    token_a = _login(ctx.client)
    create = ctx.client.post(
        "/api/v1/render-jobs",
        headers={"Authorization": f"Bearer {token_a}"},
        json=create_request().model_dump(),
    )
    job = create.json()
    # 另一用户
    token_b_resp = ctx.client.post(
        "/api/v1/auth/wechat-login", json={"code": "openid-other"}
    )
    token_b = token_b_resp.json()["session_token"]
    response = ctx.client.put(
        f"/api/v1/render-jobs/{job['id']}/scenes/{job['scenes'][0]['id']}/preview-artifact",
        headers={"Authorization": f"Bearer {token_b}"},
    )
    assert response.status_code == 404
