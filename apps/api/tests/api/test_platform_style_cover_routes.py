import base64
import io
from collections.abc import Generator
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import Settings, get_settings
from app.core.storage import (
    StorageDownload,
    StorageObject,
    StorageObjectNotFoundError,
    StorageObjectStat,
)
from app.core.tenancy import DEFAULT_TENANT_ID
from app.db import models as db_models
from app.db.base import Base
from app.db.session import get_db_session
from app.domains.identity.dependencies import CurrentSubject, require_subject
from app.domains.identity.models import TenantModuleAccess
from app.domains.scenes.builder import SceneSpecBuildInput
from app.domains.scenes.builder_v2 import build_scene_spec_v2
from app.domains.styles.cover_service import StyleCoverService
from app.domains.styles.platform_router import (
    _get_cover_service,
    _get_style_template_service,
)
from app.domains.styles.router import get_style_template_service as public_style_service
from app.domains.styles.seed import seed_default_style_templates
from app.domains.styles.service import StyleTemplateService
from app.main import app
from tests.domains.scenes.conftest import (
    current_v2_contract,
    current_v2_input,
    rect_room,
    rect_spatial_model,
    sample_layout,
)


class _MemoryStorage:
    def __init__(self) -> None:
        self.objects: dict[str, tuple[str, bytes]] = {}
        self.metadata: dict[str, dict[str, str]] = {}

    def put_bytes(
        self,
        path: str,
        content_type: str,
        data: bytes,
        *,
        public_read: bool = False,
        metadata: dict[str, str] | None = None,
    ) -> StorageObject:
        del public_read
        self.objects[path] = (content_type, data)
        self.metadata[path] = dict(metadata or {})
        return StorageObject(
            path=path,
            url=f"memory://{path}",
            content_type=content_type,
            size_bytes=len(data),
        )

    def stat_object(self, path: str) -> StorageObjectStat:
        if path not in self.objects:
            raise StorageObjectNotFoundError(path)
        content_type, data = self.objects[path]
        return StorageObjectStat(
            path=path,
            content_type=content_type,
            size_bytes=len(data),
            metadata=dict(self.metadata.get(path, {})),
        )

    def open_object(self, path: str) -> StorageDownload:
        content_type, data = self.objects[path]
        return StorageDownload(
            body=io.BytesIO(data), content_type=content_type, content_length=len(data)
        )

    def signed_url(self, path: str, expires_seconds: int) -> str:
        return f"https://assets.example/{path}?expires={expires_seconds}"

    def delete_object(self, path: str) -> None:
        self.objects.pop(path, None)
        self.metadata.pop(path, None)


def _valid_png_base64(width: int = 320, height: int = 256, color=(210, 190, 160)) -> str:
    buf = io.BytesIO()
    Image.new("RGB", (width, height), color).save(buf, format="PNG")
    return base64.b64encode(buf.getvalue()).decode("ascii")


def _make_platform_subject() -> CurrentSubject:
    return CurrentSubject(
        identity_user_id="platform-user-id",
        tenant_id=None,
        membership_id=None,
        session_id="platform-session-id",
        client_id="platform-admin-web",
        client_type="web",
        subject_scope="platform",
        roles=["platform-admin"],
        permissions=["platform:style:manage"],
        permission_version=1,
        session_expires_at=datetime.now(UTC) + timedelta(days=1),
    )


def _make_platform_subject_no_permission() -> CurrentSubject:
    return CurrentSubject(
        identity_user_id="platform-user-id",
        tenant_id=None,
        membership_id=None,
        session_id="platform-session-id",
        client_id="platform-admin-web",
        client_type="web",
        subject_scope="platform",
        roles=["platform-admin"],
        permissions=[],
        permission_version=1,
        session_expires_at=datetime.now(UTC) + timedelta(days=1),
    )


def _make_tenant_subject() -> CurrentSubject:
    return CurrentSubject(
        identity_user_id="tenant-user-id",
        tenant_id=DEFAULT_TENANT_ID,
        membership_id="tenant-membership-id",
        session_id="tenant-session-id",
        client_id="supply-web",
        client_type="web",
        subject_scope="tenant",
        roles=["ops-admin"],
        permissions=["admin:config:write"],
        permission_version=1,
        session_expires_at=datetime.now(UTC) + timedelta(days=1),
    )


@pytest.fixture
def storage() -> _MemoryStorage:
    return _MemoryStorage()


@pytest.fixture
def db_session_factory():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    with factory() as seed_session:
        seed_default_style_templates(seed_session)
        for code in ("render", "ops"):
            seed_session.add(
                TenantModuleAccess(
                    id=f"mod-{code}",
                    tenant_id=DEFAULT_TENANT_ID,
                    module_code=code,
                    enabled=True,
                )
            )
        seed_session.commit()
    return factory


def _override_db(factory):
    def override() -> Generator[Session, None, None]:
        session = factory()
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    return override


def _build_client(factory, storage, subject_factory) -> TestClient:
    db_override = _override_db(factory)
    app.dependency_overrides[get_db_session] = db_override
    app.dependency_overrides[require_subject] = subject_factory
    app.dependency_overrides[get_settings] = lambda: Settings(
        admin_local_username="local-admin",
        admin_local_password="local-admin-password",
    )

    def override_style_service() -> Generator[StyleTemplateService, None, None]:
        gen = db_override()
        session = next(gen)
        try:
            yield StyleTemplateService(db_session=session, storage=storage)
        finally:
            try:
                next(gen)
            except StopIteration:
                pass

    def override_cover_service() -> Generator[StyleCoverService, None, None]:
        gen = db_override()
        session = next(gen)
        try:
            yield StyleCoverService(db_session=session, storage=storage)
        finally:
            try:
                next(gen)
            except StopIteration:
                pass

    app.dependency_overrides[_get_style_template_service] = override_style_service
    app.dependency_overrides[_get_cover_service] = override_cover_service
    app.dependency_overrides[public_style_service] = override_style_service
    return TestClient(app)


@pytest.fixture(autouse=True)
def _clear_overrides():
    yield
    app.dependency_overrides.clear()


def _first_template_id(factory) -> str:
    with factory() as s:
        return s.scalars(select(db_models.StyleTemplate.id)).first()


def test_platform_cover_set_cas_and_public_read(db_session_factory, storage):
    client = _build_client(db_session_factory, storage, _make_platform_subject)
    tid = _first_template_id(db_session_factory)

    # 1) 初始无封面：expected=null 设置成功
    resp = client.put(
        f"/api/v1/platform/style-templates/{tid}/cover",
        json={
            "image_base64": _valid_png_base64(),
            "mime_type": "image/png",
            "expected_cover_content_hash": None,
            "source_name": "现代简约封面",
            "license_name": "内部授权",
        },
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    first_hash = body["content_hash"]
    assert body["created"] is True
    # 内容寻址路径
    assert f"style-covers/{tid}/{first_hash}.png" in storage.objects
    # metadata 含 sha256
    assert storage.metadata[f"style-covers/{tid}/{first_hash}.png"]["sha256"] == first_hash

    # 2) 双读：公开契约返回 cover_content_hash
    pub = client.get("/api/v1/style-templates")
    assert pub.status_code == 200
    match = [t for t in pub.json() if t["id"] == tid][0]
    assert match["cover_content_hash"] == first_hash
    assert match["cover_image_url"] is not None

    # 3) 用 stale expected 替换 -> 409，不切换指针
    conflict = client.put(
        f"/api/v1/platform/style-templates/{tid}/cover",
        json={
            "image_base64": _valid_png_base64(color=(1, 2, 3)),
            "mime_type": "image/png",
            "expected_cover_content_hash": None,  # stale
            "license_name": "内部授权",
        },
    )
    assert conflict.status_code == 409
    pub2 = client.get("/api/v1/style-templates")
    assert [t for t in pub2.json() if t["id"] == tid][0]["cover_content_hash"] == first_hash

    # 4) 同内容重复设置（幂等复用）：hash 不变，created=False
    same = client.put(
        f"/api/v1/platform/style-templates/{tid}/cover",
        json={
            "image_base64": _valid_png_base64(),
            "mime_type": "image/png",
            "expected_cover_content_hash": first_hash,
            "license_name": "内部授权",
        },
    )
    assert same.status_code == 200
    assert same.json()["content_hash"] == first_hash
    assert same.json()["created"] is False

    # 5) 清除：If-Match 错误 -> 409；正确 -> 204
    bad = client.delete(
        f"/api/v1/platform/style-templates/{tid}/cover",
        headers={"If-Match": "wrong-hash"},
    )
    assert bad.status_code == 409
    ok = client.delete(
        f"/api/v1/platform/style-templates/{tid}/cover",
        headers={"If-Match": first_hash},
    )
    assert ok.status_code == 204
    pub3 = client.get("/api/v1/style-templates")
    assert [t for t in pub3.json() if t["id"] == tid][0]["cover_content_hash"] is None


def test_platform_cover_requires_permission(db_session_factory, storage):
    tid = _first_template_id(db_session_factory)
    payload = {
        "image_base64": _valid_png_base64(),
        "mime_type": "image/png",
        "expected_cover_content_hash": None,
        "license_name": "内部授权",
    }
    # 缺权限 platform -> 403
    client = _build_client(db_session_factory, storage, _make_platform_subject_no_permission)
    assert (
        client.put(f"/api/v1/platform/style-templates/{tid}/cover", json=payload).status_code == 403
    )
    # tenant subject -> 403 (wrong scope)
    client2 = _build_client(db_session_factory, storage, _make_tenant_subject)
    assert (
        client2.put(f"/api/v1/platform/style-templates/{tid}/cover", json=payload).status_code
        == 403
    )
    assert client2.get("/api/v1/platform/style-templates").status_code == 403
    preview = {"style_name": "现代简约", "prompt_config": {}}
    assert (
        client.post(
            "/api/v1/platform/style-templates/prompt-preview", json=preview
        ).status_code
        == 403
    )
    assert (
        client2.post(
            "/api/v1/platform/style-templates/prompt-preview", json=preview
        ).status_code
        == 403
    )


def test_platform_cover_license_required(db_session_factory, storage):
    client = _build_client(db_session_factory, storage, _make_platform_subject)
    tid = _first_template_id(db_session_factory)
    resp = client.put(
        f"/api/v1/platform/style-templates/{tid}/cover",
        json={
            "image_base64": _valid_png_base64(),
            "mime_type": "image/png",
            "expected_cover_content_hash": None,
            "license_name": None,
        },
    )
    assert resp.status_code == 422


def test_platform_cover_clear_missing_if_match(db_session_factory, storage):
    client = _build_client(db_session_factory, storage, _make_platform_subject)
    tid = _first_template_id(db_session_factory)
    resp = client.delete(f"/api/v1/platform/style-templates/{tid}/cover")
    assert resp.status_code == 422


def test_platform_cover_set_missing_expected_hash_returns_422(db_session_factory, storage):
    # P2-2：expected_cover_content_hash 必填可空，省略字段 → 422
    client = _build_client(db_session_factory, storage, _make_platform_subject)
    tid = _first_template_id(db_session_factory)
    resp = client.put(
        f"/api/v1/platform/style-templates/{tid}/cover",
        json={
            "image_base64": _valid_png_base64(),
            "mime_type": "image/png",
            "license_name": "内部授权",
            # 省略 expected_cover_content_hash
        },
    )
    assert resp.status_code == 422


def test_platform_cover_set_source_field_max_length(db_session_factory, storage):
    # P2-3：source_name/source_url/license_name 与 DB 列长度对齐（128/512/128）
    client = _build_client(db_session_factory, storage, _make_platform_subject)
    tid = _first_template_id(db_session_factory)
    base = {
        "image_base64": _valid_png_base64(),
        "mime_type": "image/png",
        "expected_cover_content_hash": None,
        "license_name": "内部授权",
    }
    # 边界内：128/512/128 通过
    ok = client.put(
        f"/api/v1/platform/style-templates/{tid}/cover",
        json={
            **base,
            "source_name": "n" * 128,
            "source_url": "u" * 512,
            "license_name": "l" * 128,
        },
    )
    assert ok.status_code == 200, ok.text
    # 超界：source_name 129 → 422
    over = client.put(
        f"/api/v1/platform/style-templates/{tid}/cover",
        json={**base, "source_name": "n" * 129},
    )
    assert over.status_code == 422
    # 超界：source_url 513 → 422
    over_url = client.put(
        f"/api/v1/platform/style-templates/{tid}/cover",
        json={**base, "source_url": "u" * 513},
    )
    assert over_url.status_code == 422


def _template_audit_events(factory):
    from app.domains.identity.models import IdentityAuditEvent

    with factory() as s:
        return [
            (e.action, e.result, e.error_code)
            for e in s.scalars(select(IdentityAuditEvent)).all()
            if e.target_type == "style_template"
        ]


def test_platform_style_template_exposes_config_identity_and_warnings(
    db_session_factory, storage
):
    client = _build_client(db_session_factory, storage, _make_platform_subject)
    template = client.get("/api/v1/platform/style-templates").json()[0]

    assert template["style_kit_revision"] == 1
    assert len(template["style_kit_content_hash"]) == 64
    assert template["prompt_config_warnings"] == [
        "lighting 与结构化灯光同时存在；生成时以结构化灯光为准"
    ]


def test_platform_style_prompt_preview_reuses_production_compiler(
    db_session_factory, storage
):
    client = _build_client(db_session_factory, storage, _make_platform_subject)
    template = client.get("/api/v1/platform/style-templates").json()[0]
    prompt_config = dict(template["prompt_config"])
    prompt_config["legacy_unused"] = "kept"

    response = client.post(
        "/api/v1/platform/style-templates/prompt-preview",
        json={
            "style_name": template["name"],
            "room_type": "客餐厅",
            "prompt_config": prompt_config,
            "style_kit_config": template["style_kit_config"],
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["context_mode"] == "style_fragment"
    assert "地面偏好为微水泥、浅色" in payload["prompt"]
    assert "天花偏好为白色、简洁" in payload["prompt"]
    assert "色温约5000K" in payload["prompt"]
    assert payload["prompt_template_version"] == "render-prompt-v14"
    assert len(payload["prompt_template_hash"]) == 64
    assert payload["style_kit_compiler_version"] == "style-kit-prompt-v1"
    assert any("legacy_unused" in warning for warning in payload["warnings"])


def test_platform_style_prompt_preview_rejects_invalid_frozen_scene_payload(
    db_session_factory, storage
):
    client = _build_client(db_session_factory, storage, _make_platform_subject)

    response = client.post(
        "/api/v1/platform/style-templates/prompt-preview",
        json={
            "style_name": "现代简约",
            "scene_spec": {},
        },
    )

    assert response.status_code == 422


def test_platform_style_prompt_preview_accepts_caller_supplied_frozen_scene(
    db_session_factory, storage
):
    room = rect_room()
    inp = current_v2_input(
        SceneSpecBuildInput(
            structure_snapshot_id="preview-structure",
            structure_hash="preview-structure-hash",
            spatial_model=rect_spatial_model(room=room),
            target_room_id=room.id,
            furniture_layout=sample_layout(room, "preview-structure-hash"),
            style_template_id="style-1",
            style_template_code="modern_minimal",
            style_prompt_config={"style_keywords": ["简洁"]},
        )
    )
    spec = build_scene_spec_v2(
        inp,
        input_contract=current_v2_contract(inp),
        style_name="现代简约",
        room_type="客厅",
    )
    client = _build_client(db_session_factory, storage, _make_platform_subject)

    response = client.post(
        "/api/v1/platform/style-templates/prompt-preview",
        json={
            "style_name": "暖色方案",
            "prompt_config": {"style_keywords": ["柔和奶油色"]},
            "scene_spec": spec.model_dump(mode="json"),
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["context_mode"] == "frozen_scene"
    assert payload["scene_spec_content_hash"] == spec.metadata.content_hash
    assert payload["camera_hash"] == spec.presentation.viewport_contract.camera_hash
    assert payload["room_type"] == "客厅"
    assert "风格：暖色方案，关键词：柔和奶油色" in payload["prompt"]
    assert "机位与构图硬约束" in payload["prompt"]


def test_platform_style_write_rejects_unconsumable_prompt_field(
    db_session_factory, storage
):
    client = _build_client(db_session_factory, storage, _make_platform_subject)
    tid = _first_template_id(db_session_factory)

    response = client.patch(
        f"/api/v1/platform/style-templates/{tid}",
        json={"prompt_config": {"style_keywords": "不是数组"}},
    )

    assert response.status_code == 422


def test_template_create_conflict_audit_survives_rollback(db_session_factory, storage, monkeypatch):
    # P2-2：code 冲突 409 → 独立事务 conflict 审计落库（业务回滚不影响）
    import app.domains.styles.platform_router as pr

    monkeypatch.setattr(pr, "SessionLocal", db_session_factory)
    client = _build_client(db_session_factory, storage, _make_platform_subject)
    # 已有模板 code 列表，取一个触发冲突
    with db_session_factory() as s:
        existing_code = s.scalars(select(db_models.StyleTemplate.code)).first()
    resp = client.post(
        "/api/v1/platform/style-templates",
        json={
            "code": existing_code,
            "name": "冲突模板",
            "description": "d",
            "enabled": True,
            "prompt_config": {},
        },
    )
    assert resp.status_code == 409
    events = _template_audit_events(db_session_factory)
    assert (
        "style_template.create",
        "conflict",
        "style_template_code_conflict",
    ) in events


def test_template_create_base_not_found_audit(db_session_factory, storage, monkeypatch):
    # P2-2：基底不存在 422 → 独立 failure 审计
    import app.domains.styles.platform_router as pr

    monkeypatch.setattr(pr, "SessionLocal", db_session_factory)
    client = _build_client(db_session_factory, storage, _make_platform_subject)
    resp = client.post(
        "/api/v1/platform/style-templates",
        json={
            "code": "new_code_x",
            "name": "新模板",
            "description": "d",
            "enabled": True,
            "prompt_config": {},
            "base_template_id": "missing-base",
        },
    )
    assert resp.status_code == 422
    events = _template_audit_events(db_session_factory)
    assert (
        "style_template.create",
        "failure",
        "style_template_base_not_found",
    ) in events


def test_template_update_not_found_audit(db_session_factory, storage, monkeypatch):
    # P2-2：update 404 → 独立 failure 审计
    import app.domains.styles.platform_router as pr

    monkeypatch.setattr(pr, "SessionLocal", db_session_factory)
    client = _build_client(db_session_factory, storage, _make_platform_subject)
    resp = client.patch(
        "/api/v1/platform/style-templates/missing-template",
        json={"name": "x"},
    )
    assert resp.status_code == 404
    events = _template_audit_events(db_session_factory)
    assert (
        "style_template.update",
        "failure",
        "style_template_not_found",
    ) in events
