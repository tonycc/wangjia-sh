"""免费 3D 预览端点测试：不建 RenderJob、不扣额度、不触发 AI。"""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker

from app.core.tenancy import DEFAULT_TENANT_ID
from app.db import models as db_models
from app.db.base import Base
from app.domains.floorplans.service import FloorPlanService
from app.domains.scene_compiler.service import SceneCompilerService
from app.domains.scenes.service import SceneSpecSnapshotService
from app.integrations.kujiale.cache import KujialeCache
from app.integrations.kujiale.mock import MockKujialeAdapter
from tests.helpers.ai_models import seed_default_ai_model

from .test_service import MemoryStorage


@pytest.fixture
def db_session() -> Session:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine, autoflush=False, autocommit=False)()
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


def _compiler(db_session: Session) -> SceneCompilerService:
    return SceneCompilerService(
        db_session,
        storage=MemoryStorage(prefix="compiled"),
        settings=SimpleNamespace(storage_url_expire_seconds=600),
        design_model_storage=MemoryStorage(prefix="design"),
    )


def _structure_snapshot_id(db_session: Session) -> str:
    fp = FloorPlanService(
        db_session=db_session,
        adapter=MockKujialeAdapter(),
        cache=KujialeCache(db_session),
    )
    snapshots = fp.create_snapshots("kjl-sz-sunshine-a2")
    return snapshots.structure_snapshot.id


def _render_jobs(db_session: Session) -> list[db_models.RenderJob]:
    return list(db_session.scalars(select(db_models.RenderJob)))


def test_room_preview_creates_no_render_job_and_signs_urls(
    db_session: Session, user: db_models.User
) -> None:
    snapshot_id = _structure_snapshot_id(db_session)
    db_session.commit()

    response = _compiler(db_session).ensure_room_preview_artifact(
        user_id=user.id,
        tenant_id=DEFAULT_TENANT_ID,
        structure_snapshot_id=snapshot_id,
        room_id="843",
    )

    # 不产生 RenderJob / RenderScene（即不扣额度、不进入 AI 队列）
    assert _render_jobs(db_session) == []
    # 出参签名 URL：整体 GLB 来自编译桶
    assert response.glb_url.startswith("https://compiled/")
    assert response.scene_spec_snapshot_id
    assert response.manifest.target_room_id == "843"
    dumped = response.model_dump(mode="json")
    # BINDING-CONTEXT-001-C：preview manifest 不再下发逐 slot binding_token。
    assert dumped["manifest"]["furniture_bindings"]
    assert all(
        "binding_token" not in item
        for item in dumped["manifest"]["furniture_bindings"]
    )


def test_room_preview_is_idempotent_reused(
    db_session: Session, user: db_models.User
) -> None:
    snapshot_id = _structure_snapshot_id(db_session)
    db_session.commit()
    service = _compiler(db_session)

    first = service.ensure_room_preview_artifact(
        user_id=user.id,
        tenant_id=DEFAULT_TENANT_ID,
        structure_snapshot_id=snapshot_id,
        room_id="843",
    )
    second = service.ensure_room_preview_artifact(
        user_id=user.id,
        tenant_id=DEFAULT_TENANT_ID,
        structure_snapshot_id=snapshot_id,
        room_id="843",
    )

    assert first.reused is False
    assert second.reused is True
    assert first.glb_content_hash == second.glb_content_hash
    assert first.artifact_id == second.artifact_id


def test_room_preview_recompiles_when_catalog_changes(
    db_session: Session, user: db_models.User
) -> None:
    """ASSET-ROOT-001 P5：目录变化后命中缓存须重编译，而非 stuck 旧 manifest。

    房间 843 有 1 个 slot（storage）。首次空目录编译 → binding unresolved；
    随后 seed 一个 storage 类 active 资产 → 二次请求应触发重编译（reused=False），
    且新 manifest 的 asset_bindings_hash 与旧行不同。
    """
    from tests.domains.design_assets._ready_asset import seed_ready_asset

    snapshot_id = _structure_snapshot_id(db_session)
    db_session.commit()
    service = _compiler(db_session)

    first = service.ensure_room_preview_artifact(
        user_id=user.id,
        tenant_id=DEFAULT_TENANT_ID,
        structure_snapshot_id=snapshot_id,
        room_id="843",
    )
    assert first.reused is False
    first_binding = first.manifest.furniture_bindings[0]
    assert first_binding.status == "unresolved"

    # 目录变化：上线一个能匹配该 slot 的资产
    seed_ready_asset(
        db_session,
        tenant_id=DEFAULT_TENANT_ID,
        asset_id="cab-1",
        code="cabinet",
        name="储物柜",
        semantic_category="storage",
    )

    second = service.ensure_room_preview_artifact(
        user_id=user.id,
        tenant_id=DEFAULT_TENANT_ID,
        structure_snapshot_id=snapshot_id,
        room_id="843",
    )
    assert second.reused is False, "目录变化后仍返回缓存旧 manifest（stuck）"
    assert second.artifact_id != first.artifact_id
    assert second.manifest.asset_bindings_hash != first.manifest.asset_bindings_hash
    assert second.manifest.furniture_bindings[0].status == "resolved"
    spec = SceneSpecSnapshotService(db_session).load_spec(
        tenant_id=DEFAULT_TENANT_ID,
        snapshot_id=second.scene_spec_snapshot_id,
    )
    furniture = spec.design.furniture_instances[0]
    assert furniture.asset_id == "cab-1"
    assert furniture.width_mm / furniture.depth_mm == pytest.approx(
        2000 / 900,
        abs=0.002,
    )


def test_room_preview_unknown_room_404(db_session: Session, user: db_models.User) -> None:
    snapshot_id = _structure_snapshot_id(db_session)
    db_session.commit()
    with pytest.raises(Exception) as excinfo:
        _compiler(db_session).ensure_room_preview_artifact(
            user_id=user.id,
            tenant_id=DEFAULT_TENANT_ID,
            structure_snapshot_id=snapshot_id,
            room_id="no-such-room",
        )
    assert getattr(excinfo.value, "code", "") == "room_not_found"


def test_room_preview_wrong_user_404(db_session: Session, user: db_models.User) -> None:
    snapshot_id = _structure_snapshot_id(db_session)
    # 把快照标记为他人私有，验证越权访问被拦截
    snap = db_session.get(db_models.StructureSnapshot, snapshot_id)
    snap.created_by_user_id = "owner-x"
    db_session.commit()
    with pytest.raises(Exception) as excinfo:
        _compiler(db_session).ensure_room_preview_artifact(
            user_id="someone-else",
            tenant_id=DEFAULT_TENANT_ID,
            structure_snapshot_id=snapshot_id,
            room_id="843",
        )
    assert getattr(excinfo.value, "code", "") == "structure_snapshot_not_found"


def test_room_preview_compiles_every_room_in_mock_plan(
    db_session: Session, user: db_models.User
) -> None:
    """占位机位不得把密铺房间的免费预览打成未捕获异常。"""
    snapshot_id = _structure_snapshot_id(db_session)
    db_session.commit()
    snap = db_session.get(db_models.StructureSnapshot, snapshot_id)
    assert snap is not None
    room_ids = [
        str(room.get("roomId") or room.get("id"))
        for room in (snap.rooms or [])
        if isinstance(room, dict)
    ]
    assert room_ids
    service = _compiler(db_session)
    for room_id in room_ids:
        response = service.ensure_room_preview_artifact(
            user_id=user.id,
            tenant_id=DEFAULT_TENANT_ID,
            structure_snapshot_id=snapshot_id,
            room_id=room_id,
        )
        assert response.manifest.target_room_id == room_id
        assert response.glb_byte_size > 0


def test_layout_then_preview_reuses_authoritative_solution_and_version_probe_never_solves(
    db_session: Session, user: db_models.User, monkeypatch,
) -> None:
    """跨服务真实调用：整户布局已求解 N 次，版本探测与重复预览均增加 0 次。"""
    from unittest.mock import Mock

    from app.domains.scene_compiler.model_aware_layout import solve_model_aware_room_layout

    solve = Mock(wraps=solve_model_aware_room_layout)
    monkeypatch.setattr("app.domains.floorplans.service.solve_model_aware_room_layout", solve)
    monkeypatch.setattr("app.domains.scene_compiler.service.solve_model_aware_room_layout", solve)
    snapshot_id = _structure_snapshot_id(db_session)
    fp = FloorPlanService(db_session=db_session, adapter=MockKujialeAdapter(),
                         cache=KujialeCache(db_session))
    before = fp.get_structure_layout_version(snapshot_id, user.id)
    assert solve.call_count == 0
    layout = fp.get_structure_layout(snapshot_id, user.id)
    expected_calls = len(layout.rooms)
    assert solve.call_count == expected_calls
    assert layout.dependency_hash == before.dependency_hash
    compiler = _compiler(db_session)
    for _ in range(2):
        response = compiler.ensure_room_preview_artifact(
            user_id=user.id, tenant_id=DEFAULT_TENANT_ID, structure_snapshot_id=snapshot_id,
            room_id="843", expected_dependency_hash=layout.dependency_hash,
        )
        assert response.dependency_hash == layout.dependency_hash
    assert response.reused
    assert solve.call_count == expected_calls
    assert fp.get_structure_layout_version(snapshot_id, user.id) == before
    assert solve.call_count == expected_calls


def test_preview_rejects_changed_dependencies_before_solving_or_compiling(
    db_session: Session, user: db_models.User, monkeypatch,
) -> None:
    from unittest.mock import Mock

    from app.domains.scene_compiler.service import SceneCompilerError
    from tests.domains.design_assets._ready_asset import seed_ready_asset

    snapshot_id = _structure_snapshot_id(db_session)
    compiler = _compiler(db_session)
    first = compiler.ensure_room_preview_artifact(
        user_id=user.id, tenant_id=DEFAULT_TENANT_ID, structure_snapshot_id=snapshot_id,
        room_id="843",
    )
    seed_ready_asset(db_session, tenant_id=DEFAULT_TENANT_ID, asset_id="changed-cab",
                     code="changed-cab", name="储物柜", semantic_category="storage")
    solve = Mock(side_effect=AssertionError("版本不符时不得求解"))
    monkeypatch.setattr("app.domains.scene_compiler.service.solve_model_aware_room_layout", solve)
    monkeypatch.setattr("app.domains.scene_compiler.service.compile_preview_scene", solve)
    with pytest.raises(SceneCompilerError) as error:
        compiler.ensure_room_preview_artifact(
            user_id=user.id, tenant_id=DEFAULT_TENANT_ID, structure_snapshot_id=snapshot_id,
            room_id="843", expected_dependency_hash=first.dependency_hash,
        )
    assert error.value.code == "preview_dependency_changed"
    solve.assert_not_called()


def test_cached_preview_still_checks_snapshot_access(
    db_session: Session, user: db_models.User,
) -> None:
    from app.domains.scene_compiler.service import SceneCompilerNotFoundError

    snapshot_id = _structure_snapshot_id(db_session)
    compiler = _compiler(db_session)
    compiler.ensure_room_preview_artifact(
        user_id=user.id, tenant_id=DEFAULT_TENANT_ID, structure_snapshot_id=snapshot_id,
        room_id="843",
    )
    db_session.get(db_models.StructureSnapshot, snapshot_id).created_by_user_id = "owner-new"
    db_session.commit()
    with pytest.raises(SceneCompilerNotFoundError):
        compiler.ensure_room_preview_artifact(
            user_id=user.id, tenant_id=DEFAULT_TENANT_ID, structure_snapshot_id=snapshot_id,
            room_id="843",
        )
