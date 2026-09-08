"""渲染绑定 prepare API 路由测试（BINDING-CONTEXT-001-B，规格 §5）。"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core import secret_crypto
from app.core.config import Settings, get_settings
from app.core.tenancy import DEFAULT_TENANT_ID, TenantContext, get_default_tenant_context
from app.db import models as db_models
from app.db.base import Base
from app.db.session import get_db_session
from app.domains.ai_models.models import AiModelConfig
from app.domains.rendering.control_maps import Point2D, RoomGeometry, SpatialModel
from app.domains.users.router import get_wechat_client
from app.integrations.wechat.client import WechatLoginIdentity
from app.main import app
from tests.domains.design_assets._ready_asset import seed_ready_asset


class FakeWechatClient:
    def exchange_login_code(self, code: str) -> WechatLoginIdentity:
        return WechatLoginIdentity(openid=code)


@pytest.fixture
def ctx():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    def override_db_session():
        session = session_factory()
        try:
            yield session
        finally:
            session.close()

    test_settings = Settings(
        admin_local_password="local-admin-password",
        admin_local_username="local-admin",
        daily_free_quota=100,
    )
    tenant_context = {
        "value": TenantContext(tenant_id=DEFAULT_TENANT_ID, tenant_name="Tenant")
    }
    app.dependency_overrides[get_db_session] = override_db_session
    app.dependency_overrides[get_settings] = lambda: test_settings
    app.dependency_overrides[get_default_tenant_context] = lambda: tenant_context["value"]
    app.dependency_overrides[get_wechat_client] = lambda: FakeWechatClient()

    seed = session_factory()
    seed.add(
        AiModelConfig(
            id="model-1",
            tenant_id=DEFAULT_TENANT_ID,
            name="Default",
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

    client = TestClient(app)
    try:
        yield {"client": client, "session_factory": session_factory}
    finally:
        app.dependency_overrides.clear()


def _login(client: TestClient) -> dict:
    resp = client.post("/api/v1/auth/wechat-login", json={"code": "openid-1"})
    assert resp.status_code == 200
    return resp.json()


def _headers(session: dict) -> dict[str, str]:
    return {"Authorization": f"Bearer {session['session_token']}"}


def _seed_structure_and_style(session: Session, tenant_id: str) -> None:
    from app.domains.styles.style_kit import (
        STYLE_KIT_SCHEMA_VERSION,
        default_style_kit_for_code,
        style_kit_content_hash,
    )

    session.add(
        db_models.FloorPlanSnapshot(
            id="fp1",
            source_plan_id="plan-1",
            city="c",
            community_name="cc",
            name="n",
            area_square_meters=50,
            room_summary="s",
        )
    )
    session.add(
        db_models.StructureSnapshot(
            id="struct-1",
            floor_plan_snapshot_id="fp1",
            rooms=[{"roomId": "r1", "name": "客厅"}],
            walls=[],
            openings=[],
            element_mesh_summary=[],
        )
    )
    kit = default_style_kit_for_code("modern_minimal", prompt_config={})
    session.add(
        db_models.StyleTemplate(
            id="style-1",
            code="modern_minimal",
            name="现代简约",
            description="d",
            enabled=True,
            prompt_config={},
            style_kit_schema_version=STYLE_KIT_SCHEMA_VERSION,
            style_kit_config=kit.model_dump(mode="python"),
            style_kit_revision=1,
            style_kit_content_hash=style_kit_content_hash(kit),
        )
    )
    session.commit()


def _mock_model(monkeypatch, room_id: str = "r1") -> None:
    model = SpatialModel(
        rooms=[
            RoomGeometry(
                id=room_id,
                name="客厅",
                room_type="living_room",
                area=20.0,
                polygon=[
                    Point2D(0, 0),
                    Point2D(5000, 0),
                    Point2D(5000, 4000),
                    Point2D(0, 4000),
                ],
            )
        ],
        walls=[],
        openings=[],
        structural_elements=[],
    )
    builder = lambda: type("B", (), {"build": lambda self, source: model})()  # noqa: E731
    monkeypatch.setattr(
        "app.domains.rendering.binding_preparation.SpatialModelBuilder", builder
    )
    # freezing/create 主链路同样读 SpatialModelBuilder 与结构语义校验
    monkeypatch.setattr("app.domains.scenes.freezing.SpatialModelBuilder", builder)
    monkeypatch.setattr(
        "app.domains.rendering.service.RenderJobService._require_usable_structure",
        lambda self, structure_snapshot, plan_id: None,
    )


def test_prepare_route_returns_token_and_slots(ctx, monkeypatch) -> None:
    _mock_model(monkeypatch)
    session = _login(ctx["client"])
    db = ctx["session_factory"]()
    _seed_structure_and_style(db, DEFAULT_TENANT_ID)
    seed_ready_asset(db, tenant_id=DEFAULT_TENANT_ID, asset_id="a1")
    db.close()

    resp = ctx["client"].post(
        "/api/v1/structure-snapshots/struct-1/render-bindings/prepare",
        headers=_headers(session),
        json={"style_template_id": "style-1"},
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["binding_preparation_token"].startswith("bnd2.")
    assert body["expires_at"]
    # prepare 响应含渲染上下文（structure/layout/style）
    assert body["structure_snapshot_id"] == "struct-1"
    assert body["style_template_id"] == "style-1"
    assert isinstance(body["layout_revision"], int)
    assert len(body["slot_bindings"]) >= 1
    # P2-7：resolved slot 的 design_asset_code 应来自资产 code（不再恒为 null）
    resolved = [s for s in body["slot_bindings"] if s["status"] == "resolved"]
    assert resolved, "expected at least one resolved slot"
    assert resolved[0]["design_asset_code"] == "sofa"
    # 安全出参：不含内部 binding_result_hash/binding_set_hash/object_path
    assert "binding_result_hash" not in body["slot_bindings"][0]
    assert "binding_set_hash" not in body
    assert "preview_lod_path" not in body["slot_bindings"][0]


def test_prepare_route_404_unknown_structure(ctx, monkeypatch) -> None:
    _mock_model(monkeypatch)
    session = _login(ctx["client"])
    resp = ctx["client"].post(
        "/api/v1/structure-snapshots/missing/render-bindings/prepare",
        headers=_headers(session),
        json={"style_template_id": "style-1"},
    )
    assert resp.status_code == 404, resp.text


@pytest.mark.parametrize("group_fields", [
    {},
    {"group_id": "group", "parent_slot_id": None, "seat_index": None,
     "dining_rule_version": "dining-group-v1"},
    {"group_id": "group", "parent_slot_id": "table", "seat_index": 3,
     "dining_rule_version": "dining-group-v1"},
])
def test_prepare_route_excludes_skipped_solver_inputs(ctx, monkeypatch, group_fields) -> None:
    """内部未选中 slot 仅供冻结重放，不下发为家具，也不为其签名模型 URL。"""
    from datetime import UTC, datetime
    from types import SimpleNamespace

    session = _login(ctx["client"])
    record = {
        "slot_id": "r1:primary:0", "room_id": "r1", "status": "resolved",
        "reason_code": None, "design_asset_id": "sofa", "design_asset_code": "sofa",
        "preview_lod_path": "assets/selected.glb", "selected_in_layout": True,
        **group_fields,
    }
    snapshot = SimpleNamespace(
        expires_at=datetime.now(UTC), structure_snapshot_id="struct-1", layout_revision=0,
        style_template_id="style-1",
        slot_bindings_json=[record, {
            **record, "slot_id": "r1:central:1", "selected_in_layout": False,
            "preview_lod_path": "assets/skipped.glb",
        }],
    )
    monkeypatch.setattr(
        "app.domains.rendering.router.BindingPreparationService.prepare",
        lambda self, **kwargs: (snapshot, "bnd2.test.token"),
    )
    signed_paths = []

    def sign_url(path, ttl):
        signed_paths.append(path)
        return "https://example.com/selected.glb"

    monkeypatch.setattr(
        "app.domains.rendering.router.build_design_model_storage",
        lambda settings: SimpleNamespace(signed_url=sign_url),
    )
    response = ctx["client"].post(
        "/api/v1/structure-snapshots/struct-1/render-bindings/prepare",
        headers=_headers(session), json={"style_template_id": "style-1"},
    )
    assert response.status_code == 201, response.text
    bindings = response.json()["slot_bindings"]
    assert [binding["slot_id"] for binding in bindings] == ["r1:primary:0"]
    assert signed_paths == ["assets/selected.glb"]
    assert "selected_in_layout" not in bindings[0]
    for key in ("group_id", "parent_slot_id", "seat_index", "dining_rule_version"):
        assert bindings[0][key] == group_fields.get(key)


def test_prepare_route_requires_auth(ctx) -> None:
    resp = ctx["client"].post(
        "/api/v1/structure-snapshots/struct-1/render-bindings/prepare",
        json={"style_template_id": "style-1"},
    )
    assert resp.status_code in (401, 403)


def test_create_job_with_preparation_token_freezes_from_snapshot(ctx, monkeypatch) -> None:
    _mock_model(monkeypatch)
    session = _login(ctx["client"])
    db = ctx["session_factory"]()
    _seed_structure_and_style(db, DEFAULT_TENANT_ID)
    seed_ready_asset(db, tenant_id=DEFAULT_TENANT_ID, asset_id="a1")
    db.close()

    prepare = ctx["client"].post(
        "/api/v1/structure-snapshots/struct-1/render-bindings/prepare",
        headers=_headers(session),
        json={"style_template_id": "style-1"},
    )
    assert prepare.status_code == 201, prepare.text
    token = prepare.json()["binding_preparation_token"]

    # 相机校验唯一事实源在 perspective 模块；builder/freezing 均经 import 引用，
    # 直接 mock 源模块以覆盖所有调用点（含 viewport_contract 内部校验）。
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

    create = ctx["client"].post(
        "/api/v1/render-jobs",
        headers=_headers(session),
        json={
            "plan_id": "plan-1",
            "style_template_id": "style-1",
            "structure_snapshot_id": "struct-1",
            "binding_preparation_token": token,
            "structure_room_ids": ["r1"],
            "room_cameras": [
                {
                    "room_id": "r1",
                    "eye_x_mm": 2500,
                    "eye_y_mm": 300,
                    "target_x_mm": 2500,
                    "target_y_mm": 3700,
                    "eye_height_mm": 1600,
                    "target_height_mm": 1000,
                    "fov_horizontal_deg": 65,
                }
            ],
        },
    )
    assert create.status_code == 201, create.text

    # 快照已被消费（同一事务标记）：service 层校验第二次提交 → consumed。
    # API 层第二次提交会先被配额闸拦截（产品行为），故此处直接验证快照状态。
    db = ctx["session_factory"]()
    from app.db import models as db_models
    from app.domains.rendering.binding_preparation import (
        BindingPreparationError,
        BindingPreparationService,
    )

    prep = db.query(db_models.RenderBindingPreparationSnapshot).one()
    assert prep.consumed_render_job_id is not None
    with pytest.raises(BindingPreparationError) as exc:
        BindingPreparationService(db).load_for_submit(
            token=token,
            user_id=prep.identity_user_id,
            tenant_id=prep.tenant_id,
            structure_snapshot_id="struct-1",
            structure_room_ids=["r1"],
            style_template_id="style-1",
        )
    assert exc.value.code == "binding_preparation_consumed"
    db.close()


def test_prepare_route_rejects_partial_invalid_rooms(ctx, monkeypatch) -> None:
    # P2-6：请求含有效+不存在房间 → 拒绝，不静默丢弃
    _mock_model(monkeypatch)
    session = _login(ctx["client"])
    db = ctx["session_factory"]()
    _seed_structure_and_style(db, DEFAULT_TENANT_ID)
    seed_ready_asset(db, tenant_id=DEFAULT_TENANT_ID, asset_id="a1")
    db.close()

    resp = ctx["client"].post(
        "/api/v1/structure-snapshots/struct-1/render-bindings/prepare",
        headers=_headers(session),
        json={"style_template_id": "style-1", "structure_room_ids": ["r1", "ghost"]},
    )
    assert resp.status_code in (404, 422), resp.text


def test_prepare_route_rejects_duplicate_room_ids(ctx, monkeypatch) -> None:
    # P2-6：重复 room id 在 schema 层拒绝
    _mock_model(monkeypatch)
    session = _login(ctx["client"])
    db = ctx["session_factory"]()
    _seed_structure_and_style(db, DEFAULT_TENANT_ID)
    db.close()

    resp = ctx["client"].post(
        "/api/v1/structure-snapshots/struct-1/render-bindings/prepare",
        headers=_headers(session),
        json={"style_template_id": "style-1", "structure_room_ids": ["r1", "r1"]},
    )
    assert resp.status_code == 422
