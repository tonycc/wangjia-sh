"""显式启用的跨仓真实 HTTP 联调，外部系统隔离，禁止连接业务数据库。"""

import os
import socket
import subprocess
import threading
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Annotated

import pytest
import uvicorn
from fastapi import Depends
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker

from app.core import secret_crypto, token_blocklist
from app.core.config import Settings, get_settings
from app.core.security import create_session_token
from app.core.tenancy import DEFAULT_TENANT_ID
from app.db import models
from app.db.base import Base
from app.db.session import get_db_session
from app.domains.floorplans.router import get_layout_service
from app.domains.floorplans.service import FloorPlanService
from app.domains.rendering import router as rendering_router
from app.domains.scene_compiler import router as compiler_router
from app.domains.scenes.service import SceneSpecSnapshotService
from app.main import create_app
from tests.api.test_design_asset_operations_routes import MemoryStorage
from tests.domains.design_assets._ready_asset import seed_ready_asset
from tests.domains.scenes.test_device_generation_freezing import seed_device_installation_case
from tests.domains.scenes.test_dining_generation_freezing import _seed_dining
from tests.domains.test_render_job_creation import build_service
from tests.helpers.ai_models import seed_default_ai_model


@pytest.mark.parametrize("scenario", [
    "ordinary", "dining", "wall", "kitchen_wall_cabinet", "rug", "sofa-left", "sofa-right",
])
def test_miniapp_over_real_http(tmp_path, monkeypatch, scenario):
    root_value = os.environ.get("SEM_LAYOUT_MINIAPP_ROOT")
    if not root_value:
        pytest.skip("需显式设置小程序仓库 SEM_LAYOUT_MINIAPP_ROOT")
    root = Path(root_value).resolve()
    assert (root / "tests/semantic-layout-http.test.ts").is_file()
    engine = create_engine(f"sqlite:///{tmp_path / 'cross-repo.sqlite'}")
    Base.metadata.create_all(engine)
    sessions = sessionmaker(engine, autoflush=False, expire_on_commit=False)
    settings = Settings(_env_file=None, daily_free_quota=100)
    # Redis、对象存储、队列均为边界替身；签名鉴权与业务服务不替换。
    monkeypatch.setattr(token_blocklist, "_redis_client", SimpleNamespace(exists=lambda _: 0))
    monkeypatch.setattr(secret_crypto, "get_settings", lambda: settings)
    storage = MemoryStorage()
    monkeypatch.setattr(rendering_router, "build_design_model_storage", lambda _: storage)
    monkeypatch.setattr(compiler_router, "build_storage", lambda _: storage)
    monkeypatch.setattr(compiler_router, "build_design_model_storage", lambda _: storage)
    # 统计真实求解/编译次数，验证 HTTP 往返确实命中缓存，而非仅返回相同数据。
    from app.domains.floorplans import service as floorplan_module
    from app.domains.scene_compiler import service as compiler_module

    work_calls: list[str] = []

    def counted(function, phase):
        def run(*args, **kwargs):
            work_calls.append(phase)
            return function(*args, **kwargs)
        return run

    for module in (floorplan_module, compiler_module):
        monkeypatch.setattr(module, "solve_model_aware_room_layout",
                            counted(module.solve_model_aware_room_layout, "solve"))
    monkeypatch.setattr(compiler_module, "compile_preview_scene",
                        counted(compiler_module.compile_preview_scene, "compile"))
    with sessions() as db:
        user = models.User(id="http-user", openid="http-synthetic-user")
        db.add(user)
        db.commit()
        seed_default_ai_model(db)
        if scenario == "dining":
            _seed_dining(db)
        elif scenario.startswith("sofa-"):
            from app.domains.design_assets.models import DesignAssetVersion
            from tests.domains.rendering.test_sofa_and_rug import shape

            asset = seed_ready_asset(
                db, tenant_id=DEFAULT_TENANT_ID, semantic_category="sofa",
                width_mm=2800, depth_mm=1700, height_mm=900,
            )
            db.get(DesignAssetVersion, asset.active_version_id).anchor_json = {
                "sofa_v1": shape(scenario.split("-")[1]).model_dump(mode="json"),
            }
            db.commit()
        elif scenario == "rug":
            seed_ready_asset(db, tenant_id=DEFAULT_TENANT_ID, semantic_category="rug",
                             width_mm=1800, depth_mm=1400, height_mm=10)
        else:
            seed_ready_asset(db, tenant_id=DEFAULT_TENANT_ID)
        service, _ = build_service(db)
        from app.domains.styles.seed import seed_default_style_templates

        seed_default_style_templates(db)
        result = service.floorplan_service.create_snapshots("kjl-sz-sunshine-a2")
        snapshot = db.get(models.StructureSnapshot, result.structure_snapshot.id)
        room_id = str(snapshot.rooms[0]["roomId"])
        if scenario == "dining":
            snapshot.rooms = [
                {**r, "name": "餐厅", "roomType": "餐厅"} if str(r["roomId"]) == room_id else r
                for r in snapshot.rooms
            ]
        if scenario == "rug" or scenario.startswith("sofa-"):
            snapshot.rooms = [
                {**r, "name": "客厅", "roomType": "客厅"} if str(r["roomId"]) == room_id else r
                for r in snapshot.rooms
            ]
        if scenario == "ordinary":
            # 本轮用非默认层高的普通房间，确保真 HTTP 路径没有退回 2.8 米。
            snapshot.walls = [{**wall, "interval": {"s": 0, "e": 3200}} for wall in snapshot.walls]
            snapshot.element_mesh_summary = [
                element for element in snapshot.element_mesh_summary
                if str(element.get("tp") or element.get("type") or "").casefold() != "floorhole"
            ]
        snapshot.created_by_user_id = user.id
        db.commit()
        if scenario in {"wall", "kitchen_wall_cabinet"}:
            _, _, snapshot, _, _, _ = seed_device_installation_case(
                db, user, "wall_lamp" if scenario == "wall" else scenario, "wall", 0,
            )
            room_id = str(snapshot.rooms[0]["roomId"])
        snapshot_id = snapshot.id

    app = create_app()
    def get_db():
        with sessions() as db:
            yield db

    def layout_service(db: Annotated[Session, Depends(get_db_session)]):
        return FloorPlanService(db, adapter=None, cache=None, design_model_storage=storage)

    queue = []
    def render_service(db: Annotated[Session, Depends(get_db_session)]):
        service, fake_queue = build_service(db, daily_limit=100)
        fake_queue.enqueued_job_ids = queue
        return service

    app.dependency_overrides[get_db_session] = get_db
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_layout_service] = layout_service
    app.dependency_overrides[rendering_router.get_render_job_service] = render_service

    # 仅此测试进程注册；这些接口不进入生产 app 或 OpenAPI 生成。
    @app.get("/__acceptance/fixture")
    def fixture():
        return {
            "snapshot": snapshot_id, "room": room_id, "scenario": scenario,
            "session": {"user_id": "http-user", "phone_bound": True,
                        "session_token": create_session_token("http-user", settings)},
        }

    @app.post("/__acceptance/expire")
    def expire():
        with sessions() as db:
            for row in db.scalars(select(models.RenderBindingPreparationSnapshot)):
                row.expires_at = datetime.now(UTC) - timedelta(seconds=5)
            db.commit()
        return {"expired": True}

    @app.get("/__acceptance/preview-work")
    def preview_work():
        return {"solve": work_calls.count("solve"), "compile": work_calls.count("compile")}

    @app.post("/__acceptance/sofa-change")
    def sofa_change():
        from app.domains.design_assets.models import DesignAssetVersion

        with sessions() as db:
            for version in db.scalars(select(DesignAssetVersion)):
                raw = (version.anchor_json or {}).get("sofa_v1")
                if raw:
                    version.anchor_json = {**version.anchor_json, "sofa_v1": {
                        **raw, "chaise_side": "right" if raw["chaise_side"] == "left" else "left",
                    }}
            db.commit()
        return {"changed": True}

    @app.get("/__acceptance/frozen")
    def frozen():
        with sessions() as db:
            scenes = list(db.scalars(select(models.RenderScene)))
            specs = [SceneSpecSnapshotService(db).load_spec(
                tenant_id=DEFAULT_TENANT_ID, snapshot_id=s.scene_spec_snapshot_id,
            ).model_dump(mode="json") for s in scenes]
            return {"specs": specs, "queued": len(queue)}

    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    # 关闭生产 lifespan：不能运行默认数据库播种或后台任务。
    server = uvicorn.Server(uvicorn.Config(app, log_level="error", lifespan="off"))
    thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
    try:
        thread.start()
        for _ in range(200):
            if server.started:
                break
            if not thread.is_alive():
                raise RuntimeError("隔离 HTTP 服务启动失败")
            time.sleep(0.025)
        assert server.started
        result = subprocess.run(
            ["npm", "test", "--", "tests/semantic-layout-http.test.ts", "--reporter=dot"],
            cwd=root, env={**os.environ, "SEM_LAYOUT_HTTP_URL": f"http://127.0.0.1:{port}"},
            capture_output=True, text=True, timeout=180,
        )
        assert result.returncode == 0, result.stdout + result.stderr
        if scenario == "ordinary":
            with sessions() as db:
                row = db.get(models.StructureSnapshot, snapshot_id)
                service = FloorPlanService(db, adapter=None, cache=None)
                response = service._to_structure_snapshot(row)
                facts = {item.room_id: item for item in response.room_ceilings}
                assert facts[room_id].closed is True
                assert facts[room_id].height_mm == 3200
                scenes = list(db.scalars(select(models.RenderScene)))
                assert scenes
                for scene in scenes:
                    spec = SceneSpecSnapshotService(db).load_spec(
                        tenant_id=DEFAULT_TENANT_ID, snapshot_id=scene.scene_spec_snapshot_id,
                    )
                    target = next(room for room in spec.structure.rooms if room.is_target)
                    assert target.ceiling == facts[room_id]
        print(f"{scenario}: 跨仓 HTTP 客户端测试通过")
    finally:
        server.should_exit = True
        thread.join(timeout=10)
        sock.close()
        engine.dispose()
