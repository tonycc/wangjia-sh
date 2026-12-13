"""RENDER-DOC-002：按方案文档单房间建单的路由验收。"""

import math
from collections.abc import Generator
from dataclasses import dataclass

import pytest
from fastapi.testclient import TestClient
from shapely.geometry import Polygon
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import Settings, get_settings
from app.db import models as db_models
from app.db.base import Base
from app.db.session import get_db_session
from app.domains.rendering.control_maps import SpatialModelBuilder
from app.domains.rendering.structure_validation import structure_snapshot_source
from app.domains.users.router import get_wechat_client
from app.integrations.wechat.client import WechatLoginIdentity, WechatPhoneIdentity
from app.main import app
from app.workers import tasks as worker_tasks
from tests.helpers.ai_models import seed_default_ai_model

PLAN_ID = "kjl-sz-sunshine-a2"
STYLE_ID = "style-modern-minimal"


class FakeWechatClient:
    def exchange_login_code(self, code: str) -> WechatLoginIdentity:
        return WechatLoginIdentity(openid=code)

    def exchange_phone_code(self, code: str) -> WechatPhoneIdentity:
        return WechatPhoneIdentity(phone="13800000000")


@dataclass
class Context:
    client: TestClient
    session_factory: sessionmaker
    enqueued: list[str]


@pytest.fixture
def ctx() -> Generator[Context, None, None]:
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    def override_db_session() -> Generator[Session, None, None]:
        session = session_factory()
        try:
            yield session
        finally:
            session.close()

    with session_factory() as seed:
        seed_default_ai_model(seed)
        seed.commit()
    enqueued: list[str] = []
    original_delay = worker_tasks.process_render_job.delay
    worker_tasks.process_render_job.delay = enqueued.append
    app.dependency_overrides[get_db_session] = override_db_session
    app.dependency_overrides[get_settings] = lambda: Settings(
        admin_local_password="local-admin-password", daily_free_quota=3
    )
    app.dependency_overrides[get_wechat_client] = lambda: FakeWechatClient()
    try:
        yield Context(TestClient(app), session_factory, enqueued)
    finally:
        worker_tasks.process_render_job.delay = original_delay
        app.dependency_overrides.clear()


def _login(client: TestClient, openid: str = "wechat-openid-plan-render-001") -> dict:
    response = client.post("/api/v1/auth/wechat-login", json={"code": openid})
    assert response.status_code == 200
    session = response.json()
    return {"Authorization": f"Bearer {session['session_token']}"}


def _document(ctx: Context, headers: dict) -> tuple[dict, str]:
    """以 mock 户型最大房间的内点为锚点，摆一张茶几，构造最小方案文档。"""
    snapshot = ctx.client.post(f"/api/v1/floorplans/{PLAN_ID}/snapshots", headers=headers)
    assert snapshot.status_code in (200, 201), snapshot.text
    snapshot_id = snapshot.json()["structure_snapshot"]["id"]
    with ctx.session_factory() as db:
        row = db.get(db_models.StructureSnapshot, snapshot_id)
        model = SpatialModelBuilder().build(structure_snapshot_source(row))
    room = max(
        (r for r in model.rooms if len(r.polygon) >= 3),
        key=lambda r: Polygon([(p.x, p.y) for p in r.polygon]).area,
    )
    point = Polygon([(p.x, p.y) for p in room.polygon]).representative_point()
    document = {
        "schemaVersion": 1, "catalogVersion": "1", "generatorVersion": "1", "name": "测试方案",
        "source": {"kujialePlanId": PLAN_ID, "structureSnapshotId": snapshot_id},
        "nodes": {}, "walls": {}, "openings": {}, "structuralElements": {},
        "rooms": {
            "r-main": {
                "type": "living", "name": "客厅", "floorMaterialId": "floor-wood-1",
                "anchor": {"x": point.x, "y": point.y},
            },
        },
        "furniture": {
            "f-table": {
                "categoryId": "coffee-table", "presetId": "coffee-table-1",
                "x": point.x, "y": point.y, "rotation": 0,
                "width": 800, "depth": 500, "height": 450,
                "locked": False, "origin": "auto",
            },
        },
        "measurements": {},
    }
    return document, room.id


def _payload(document: dict, **overrides) -> dict:
    return {
        "plan_id": PLAN_ID, "document": document, "room_id": "r-main",
        "style_template_id": STYLE_ID, **overrides,
    }


def test_create_plan_render_job_freezes_document_room(ctx: Context) -> None:
    headers = _login(ctx.client)
    document, structure_room_id = _document(ctx, headers)

    response = ctx.client.post(
        "/api/v1/plan-render-jobs", json=_payload(document),
        headers={**headers, "Idempotency-Key": "plan-render-key-1"},
    )

    assert response.status_code == 201, response.text
    job = response.json()
    assert job["status"] == "QUEUED"
    (scene,) = job["scenes"]
    assert scene["plan_room_id"] == "r-main"
    assert scene["structure_room_id"] == structure_room_id
    assert scene["room_type"] == "客厅"
    assert scene["camera_params"]["selection_mode"] == "auto"
    assert scene["camera_viewport"] is not None
    assert ctx.enqueued == [job["id"]]
    with ctx.session_factory() as db:
        row = db.get(db_models.RenderJob, job["id"])
        assert row.plan_document_json["furniture"]["f-table"]["categoryId"] == "coffee-table"
        assert len(row.plan_document_sha256) == 64
        debit = db.scalar(
            select(db_models.DailyQuotaLedger).where(
                db_models.DailyQuotaLedger.render_job_id == job["id"]
            )
        )
        assert debit is not None and debit.delta == -1

    replay = ctx.client.post(
        "/api/v1/plan-render-jobs", json=_payload(document),
        headers={**headers, "Idempotency-Key": "plan-render-key-1"},
    )
    assert replay.status_code == 201
    assert replay.json()["id"] == job["id"]

    again = ctx.client.post("/api/v1/plan-render-jobs", json=_payload(document), headers=headers)
    assert again.status_code == 409
    assert again.json()["detail"]["code"] == "room_render_in_progress"


def test_create_plan_render_job_rejects_bad_input(ctx: Context) -> None:
    headers = _login(ctx.client)
    document, _ = _document(ctx, headers)

    missing_room = ctx.client.post(
        "/api/v1/plan-render-jobs", json=_payload(document, room_id="r-none"), headers=headers
    )
    assert missing_room.status_code == 422
    assert missing_room.json()["detail"]["code"] == "document_room_missing"

    mismatch = ctx.client.post(
        "/api/v1/plan-render-jobs", json=_payload(document, plan_id="other-plan"), headers=headers
    )
    assert mismatch.status_code == 400
    assert mismatch.json()["detail"]["code"] == "plan_mismatch"

    style = ctx.client.post(
        "/api/v1/plan-render-jobs", json=_payload(document, style_template_id="nope"),
        headers=headers,
    )
    assert style.status_code == 404

    outside_camera = ctx.client.post(
        "/api/v1/plan-render-jobs",
        json=_payload(document, camera={
            "eye": {"x": 9_000_000 / 10, "y": 0}, "target": {"x": 0, "y": 0},
            "eye_height_mm": 1400, "target_height_mm": 1100, "fov_horizontal_deg": 70,
        }),
        headers=headers,
    )
    assert outside_camera.status_code == 422
    assert outside_camera.json()["detail"]["code"] == "input_camera_invalid"

    with ctx.session_factory() as db:
        assert db.scalar(select(db_models.RenderJob.id)) is None
        assert db.scalar(select(db_models.DailyQuotaLedger.id)) is None


def test_create_plan_render_job_requires_login(ctx: Context) -> None:
    assert ctx.client.post("/api/v1/plan-render-jobs", json={}).status_code == 401


def test_preview_plan_render_cameras_matches_job_auto_camera(ctx: Context) -> None:
    headers = _login(ctx.client)
    document, _ = _document(ctx, headers)

    preview = ctx.client.post(
        "/api/v1/plan-render-cameras",
        json={"plan_id": PLAN_ID, "document": document, "room_ids": ["r-main", "r-none"]},
        headers=headers,
    )

    assert preview.status_code == 200, preview.text
    main, missing = preview.json()["cameras"]
    assert main["room_id"] == "r-main" and main["error_code"] is None
    assert missing == {
        "room_id": "r-none", "camera": None, "candidates": [],
        "error_code": "document_room_missing",
    }
    assert main["candidates"] == [main["camera"]]
    with ctx.session_factory() as db:
        assert db.scalar(select(db_models.RenderJob.id)) is None
        assert db.scalar(select(db_models.DailyQuotaLedger.id)) is None

    job = ctx.client.post("/api/v1/plan-render-jobs", json=_payload(document), headers=headers)
    assert job.status_code == 201, job.text
    params = job.json()["scenes"][0]["camera_params"]
    camera = main["camera"]
    assert [camera["eye"]["x"], camera["eye"]["y"]] == params["eye"]
    assert [camera["target"]["x"], camera["target"]["y"]] == params["target"]
    assert camera["eye_height_mm"] == params["eye_height_mm"]
    assert camera["target_height_mm"] == params["target_height_mm"]
    assert camera["fov_horizontal_deg"] == params["fov_horizontal_deg"]

    all_rooms = ctx.client.post(
        "/api/v1/plan-render-cameras", json={"plan_id": PLAN_ID, "document": document},
        headers=headers,
    )
    assert [item["room_id"] for item in all_rooms.json()["cameras"]] == ["r-main"]

    mismatch = ctx.client.post(
        "/api/v1/plan-render-cameras", json={"plan_id": "other", "document": document},
        headers=headers,
    )
    assert mismatch.status_code == 400
    assert mismatch.json()["detail"]["code"] == "plan_mismatch"


def test_preview_plan_render_cameras_requires_login(ctx: Context) -> None:
    assert ctx.client.post("/api/v1/plan-render-cameras", json={}).status_code == 401


def test_preview_plan_render_cameras_returns_distinct_candidates(ctx: Context) -> None:
    headers = _login(ctx.client)
    document, _ = _document(ctx, headers)

    response = ctx.client.post(
        "/api/v1/plan-render-cameras",
        json={"plan_id": PLAN_ID, "document": document, "candidate_count": 3},
        headers=headers,
    )

    assert response.status_code == 200, response.text
    (room,) = response.json()["cameras"]
    candidates = room["candidates"]
    assert 2 <= len(candidates) <= 3
    assert candidates[0] == room["camera"]
    for index, first in enumerate(candidates):
        for second in candidates[index + 1:]:
            eye_gap = math.dist(
                (first["eye"]["x"], first["eye"]["y"]), (second["eye"]["x"], second["eye"]["y"])
            )
            headings = [
                math.atan2(c["target"]["y"] - c["eye"]["y"], c["target"]["x"] - c["eye"]["x"])
                for c in (first, second)
            ]
            delta = headings[0] - headings[1]
            turn = abs(math.degrees(math.atan2(math.sin(delta), math.cos(delta))))
            assert eye_gap >= 1500 or turn >= 45

    # 选中非推荐候选作为用户机位建单，服务端按该机位冻结。
    chosen = candidates[1]
    job = ctx.client.post(
        "/api/v1/plan-render-jobs", json=_payload(document, camera=chosen), headers=headers
    )
    assert job.status_code == 201, job.text
    params = job.json()["scenes"][0]["camera_params"]
    assert params["selection_mode"] == "user"
    assert params["eye"] == [chosen["eye"]["x"], chosen["eye"]["y"]]

    too_many = ctx.client.post(
        "/api/v1/plan-render-cameras",
        json={"plan_id": PLAN_ID, "document": document, "candidate_count": 9},
        headers=headers,
    )
    assert too_many.status_code == 422


class _SigningStorage:
    def signed_url(self, path: str, expires_seconds: int) -> str:
        return f"https://cdn.test/{path}?expires={expires_seconds}"


def test_plan_furniture_models_requires_login(ctx: Context) -> None:
    assert ctx.client.post("/api/v1/plan-furniture-models", json={}).status_code == 401


def test_plan_furniture_models_returns_style_preview_models(ctx: Context) -> None:
    from app.domains.design_assets.models import DesignAssetDerivationJob
    from app.domains.rendering.router import get_design_model_storage
    from tests.domains.design_assets._ready_asset import seed_ready_asset

    with ctx.session_factory() as db:
        seed_ready_asset(
            db, tenant_id="system_default", asset_id="sofa-1", code="sofa-1",
            semantic_category="sofa", width_mm=2400, depth_mm=950, height_mm=850,
            with_optional=True,
        )
        db.get(DesignAssetDerivationJob, "job-sofa-1").result_manifest_json = {
            "toolchain": {"converter_version": "fbx-obj-derivation-v7"}
        }
        db.commit()
    app.dependency_overrides[get_design_model_storage] = lambda: _SigningStorage()
    headers = _login(ctx.client)
    item = {"key": "k1", "category_id": "sofa", "width_mm": 2400, "depth_mm": 950,
            "height_mm": 850, "room_type": "living"}

    response = ctx.client.post(
        "/api/v1/plan-furniture-models",
        json={
            "style_template_id": "style-1",
            "items": [item, {**item, "key": "k2", "category_id": "toilet"}],
        },
        headers=headers,
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["url_expires_in_seconds"] == 900
    resolved, missing = body["models"]
    assert resolved["key"] == "k1" and resolved["status"] == "resolved"
    assert resolved["asset_id"] == "sofa-1"
    assert resolved["url"] == "https://cdn.test/assets/preview_lod2.glb?expires=900"
    assert missing == {
        "key": "k2", "status": "unavailable", "asset_id": None, "content_hash": None,
        "url": None, "byte_size": None, "default_orientation_deg": None,
    }
    # 只读接口不扣额度
    with ctx.session_factory() as db:
        assert db.scalar(select(db_models.DailyQuotaLedger.id)) is None

    for invalid in ({"style_template_id": "style-1", "items": []},
                    {"style_template_id": "style-1", "items": [{**item, "width_mm": 0}]},
                    {"style_template_id": "style-1", "items": [{**item, "extra": 1}]},
                    {"items": [item]}):
        rejected = ctx.client.post("/api/v1/plan-furniture-models", json=invalid, headers=headers)
        assert rejected.status_code == 422


def test_plan_render_job_freezes_edited_walls_into_scene_spec(ctx: Context) -> None:
    from app.domains.scenes.service import SceneSpecSnapshotService

    headers = _login(ctx.client)
    snapshot = ctx.client.post(f"/api/v1/floorplans/{PLAN_ID}/snapshots", headers=headers)
    assert snapshot.status_code in (200, 201), snapshot.text
    snapshot_id = snapshot.json()["structure_snapshot"]["id"]

    def _w(a: str, b: str, thickness: float = 200, structure: str = "load_bearing") -> dict:
        return {
            "a": a, "b": b, "thickness": thickness,
            "bottom": 0, "top": 2800, "structure": structure,
        }

    # 提交编辑过墙体的 PlanDocument（含新增隔断墙 w-split 拆出书房 r-study）
    document = {
        "schemaVersion": 1,
        "catalogVersion": "1",
        "generatorVersion": "1",
        "name": "改墙后方案",
        "source": {"kujialePlanId": PLAN_ID, "structureSnapshotId": snapshot_id},
        "nodes": {
            "n0": {"x": 0, "y": 0},
            "n1": {"x": 4000, "y": 0},
            "n2": {"x": 8000, "y": 0},
            "n3": {"x": 8000, "y": 4000},
            "n4": {"x": 4000, "y": 4000},
            "n5": {"x": 0, "y": 4000},
        },
        "walls": {
            "w-s1": _w("n0", "n1"),
            "w-s2": _w("n1", "n2"),
            "w-e": _w("n2", "n3"),
            "w-n2": _w("n3", "n4"),
            "w-n1": _w("n4", "n5"),
            "w-w": _w("n5", "n0"),
            "w-split": _w("n1", "n4", thickness=120, structure="partition"),
        },
        "openings": {},
        "structuralElements": {},
        "rooms": {
            "r-living": {
                "type": "living",
                "name": "客厅",
                "floorMaterialId": "floor-wood-1",
                "anchor": {"x": 2000, "y": 2000},
            },
            "r-study": {
                "type": "study",
                "name": "书房",
                "floorMaterialId": "floor-wood-1",
                "anchor": {"x": 6000, "y": 2000},
            },
        },
        "furniture": {
            "f-desk": {
                "categoryId": "desk",
                "presetId": "desk-1",
                "x": 6000,
                "y": 2000,
                "rotation": 0,
                "width": 1400,
                "depth": 600,
                "height": 750,
                "locked": False,
                "origin": "user",
            },
        },
        "measurements": {},
    }

    preview = ctx.client.post(
        "/api/v1/plan-render-cameras",
        json={"plan_id": PLAN_ID, "document": document, "room_ids": ["r-study"]},
        headers=headers,
    )
    assert preview.status_code == 200, preview.text
    (study_cam,) = preview.json()["cameras"]
    assert study_cam["error_code"] is None
    assert 4000 < study_cam["camera"]["eye"]["x"] < 8000

    job_resp = ctx.client.post(
        "/api/v1/plan-render-jobs",
        json={
            "plan_id": PLAN_ID,
            "document": document,
            "room_id": "r-study",
            "style_template_id": STYLE_ID,
        },
        headers=headers,
    )
    assert job_resp.status_code == 201, job_resp.text
    (scene_payload,) = job_resp.json()["scenes"]
    assert scene_payload["plan_room_id"] == "r-study"
    assert scene_payload["structure_room_id"] == "r-study"

    with ctx.session_factory() as db:
        scene_row = db.get(db_models.RenderScene, scene_payload["id"])
        assert scene_row is not None and scene_row.scene_spec_snapshot_id is not None
        spec = SceneSpecSnapshotService(db).load_spec(
            tenant_id="system_default",
            snapshot_id=scene_row.scene_spec_snapshot_id,
        )
        wall_ids = {w.id for w in spec.structure.walls}
        assert "w-split" in wall_ids
        target_room = next(r for r in spec.structure.rooms if r.is_target)
        assert target_room.id == "r-study"
        assert all(p.x >= 4000 for p in target_room.polygon)
