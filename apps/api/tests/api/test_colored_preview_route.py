import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.base import Base
from app.db.session import get_db_session
from app.main import app


@pytest.fixture
def sqlite_session_factory():
    """Hermetic in-memory DB, 对齐其它路由测试; 让 colored-preview 的配置解析
    (get_effective_config) 不依赖开发机的真实 Postgres 状态。"""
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

    app.dependency_overrides[get_db_session] = override_db_session
    try:
        yield session_factory
    finally:
        app.dependency_overrides.clear()


def test_colored_preview_route_returns_payload(monkeypatch, sqlite_session_factory) -> None:
    from app.domains.floorplans import router as fp_router

    def _fake_generate(  # noqa: ANN001
        self, plan_id, style_name, style_prompt_config, room_name_overrides=None
    ):
        return {
            "image_url": "http://assets.test/floorplans/p1/colored-preview.png",
            "canvas": {"width": 1280, "height": 1280},
            "overlay": {
                "rooms": [
                    {"id": "843", "name": "客厅", "area_text": "20.0㎡", "cx": 100, "cy": 200}
                ],
                "compass": {"cx": 10, "cy": 20},
            },
        }

    monkeypatch.setattr(fp_router.ColoredPreviewService, "generate", _fake_generate)
    client = TestClient(app)
    resp = client.post(
        "/api/v1/floorplans/p1/colored-preview",
        json={
            "style_template_id": "missing-id",
            "room_name_overrides": [{"room_id": "843", "name": "次卧"}],
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["image_url"].endswith("colored-preview.png")
    assert body["canvas"]["width"] == 1280
    assert body["overlay"]["rooms"][0]["name"] == "客厅"


def test_colored_preview_builds_renderer_from_db_config(
    monkeypatch, sqlite_session_factory
) -> None:
    """回归: colored-preview 必须用 get_effective_config(DB) 构建 AI renderer,
    而非 env Settings。否则 admin UI 配的 provider/key 不生效, 端点 500。"""
    import uuid

    from app.core import secret_crypto
    from app.core.tenancy import DEFAULT_TENANT_ID
    from app.db import models as db_models
    from app.domains.floorplans import router as fp_router
    from app.workers import tasks as worker_tasks

    # admin UI 配的: provider=wanxiang(+key) 写在 DB; env 默认 provider=openai(来源区分)
    seed = sqlite_session_factory()
    seed.add(
        db_models.AdminConfig(
            id=str(uuid.uuid4()),
            tenant_id=DEFAULT_TENANT_ID,
            key="ai_providers",
            value_json={
                "ai_render_provider": "wanxiang",
                "wanxiang_api_key": secret_crypto.encrypt("wx-dashscope-key"),
            },
        )
    )
    seed.commit()
    seed.close()

    captured: dict = {}

    def spy_build_ai_renderer(cfg):  # noqa: ANN001
        captured["provider"] = cfg.ai_render_provider
        captured["wanxiang_api_key"] = cfg.wanxiang_api_key
        return object()  # ColoredPreviewService.generate 被打桩, renderer 不会真用

    def fake_generate(self, *args, **kwargs):  # noqa: ANN001, ANN002, ANN003
        return {
            "image_url": "http://assets.test/x.png",
            "canvas": {"width": 1, "height": 1},
            "overlay": {"rooms": [], "compass": {"cx": 0, "cy": 0}},
        }

    monkeypatch.setattr(worker_tasks, "build_ai_renderer", spy_build_ai_renderer)
    monkeypatch.setattr(fp_router.ColoredPreviewService, "generate", fake_generate)
    client = TestClient(app)
    resp = client.post(
        "/api/v1/floorplans/p1/colored-preview",
        json={"style_template_id": "missing-id", "room_name_overrides": []},
    )
    assert resp.status_code == 200, resp.text
    # 修复前: 端点传 env Settings → provider=openai; 修复后: DB → provider=wanxiang
    assert captured["provider"] == "wanxiang"
    assert captured["wanxiang_api_key"] == "wx-dashscope-key"


def test_colored_preview_returns_503_and_logs_when_renderer_unconfigured(
    monkeypatch, sqlite_session_factory, caplog
) -> None:
    """AI provider/key 未正确配置时, 构建 renderer 抛 RuntimeError →
    端点返回干净的 503 并把底层原因记入结构化日志(不再是裸 500)。"""
    import json

    from app.workers import tasks as worker_tasks

    def boom(cfg):  # noqa: ANN001
        raise RuntimeError("AI_INTERIOR_WANXIANG_API_KEY is required for wanxiang renderer")

    monkeypatch.setattr(worker_tasks, "build_ai_renderer", boom)
    caplog.set_level("INFO", logger="app.observability")

    client = TestClient(app)
    resp = client.post(
        "/api/v1/floorplans/p1/colored-preview",
        json={"style_template_id": "missing-id", "room_name_overrides": []},
    )

    assert resp.status_code == 503
    assert resp.json()["detail"] == "AI 渲染服务未配置"
    events = [
        json.loads(record.getMessage())
        for record in caplog.records
        if record.name == "app.observability"
    ]
    failed = [e for e in events if e["event"] == "floorplan.colored_preview.renderer_unavailable"]
    assert failed, "应记录 floorplan.colored_preview.renderer_unavailable 事件"
    assert failed[-1]["error_code"] == "RuntimeError"
    assert "wanxiang" in failed[-1]["reason"]
