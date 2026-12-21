"""2D 家具库图片处理、管理端 API（含租户隔离与权限）与小程序只读目录测试。"""

import io
from collections.abc import Generator
from datetime import UTC, datetime, timedelta
from typing import Annotated

import pytest
from fastapi import Depends
from fastapi.testclient import TestClient
from PIL import Image
from pydantic import ValidationError
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.security import get_current_user_id
from app.core.storage import StorageObject
from app.core.tenancy import DEFAULT_TENANT_ID
from app.db.base import Base
from app.db.session import get_db_session
from app.domains.design_assets.models import DesignAsset
from app.domains.identity.dependencies import CurrentSubject, require_subject
from app.domains.identity.models import Tenant, TenantModuleAccess
from app.domains.plan_furniture import admin_router as pf_admin_router
from app.domains.plan_furniture import router as pf_miniapp_router
from app.domains.plan_furniture.image_processor import (
    PlanFurnitureImageError,
    parse_file_name_hints,
    process_plan_furniture_image,
)
from app.domains.plan_furniture.schemas import PlanFurnitureUpdateRequest
from app.domains.plan_furniture.service import PlanFurnitureService
from app.main import app


class _MemoryStorage:
    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}

    def put_bytes(
        self,
        path: str,
        content_type: str,
        data: bytes,
        *,
        public_read: bool = False,
        metadata: dict[str, str] | None = None,
    ) -> StorageObject:
        del public_read, metadata
        self.objects[path] = data
        return StorageObject(path, f"memory://{path}", content_type, len(data))

    def signed_url(self, path: str, expires_seconds: int) -> str:
        return f"https://storage.test/{path}?expires={expires_seconds}"


def _make_png(
    size: tuple[int, int] = (200, 120),
    *,
    transparent: bool = True,
    box: tuple[int, int, int, int] = (20, 10, 180, 110),
    empty: bool = False,
) -> bytes:
    mode = "RGBA" if transparent else "RGB"
    bg = (0, 0, 0, 0) if transparent else (255, 255, 255)
    img = Image.new(mode, size, bg)
    if not empty:
        fg = (60, 70, 80, 255) if transparent else (60, 70, 80)
        for x in range(box[0], box[2]):
            for y in range(box[1], box[3]):
                img.putpixel((x, y), fg)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _subject(
    *,
    tenant_id: str = DEFAULT_TENANT_ID,
    permissions: list[str] | None = None,
    scope: str = "tenant",
) -> CurrentSubject:
    return CurrentSubject(
        identity_user_id="user-ops-1",
        tenant_id=tenant_id,
        membership_id="mem-1" if scope == "tenant" else None,
        session_id="sess-1",
        client_id="admin-web",
        client_type="web",
        subject_scope=scope,
        roles=["tenant_admin"],
        permissions=permissions
        if permissions is not None
        else [
            "design_asset:read",
            "design_asset:write",
            "design_asset:publish",
            "ops:plan_layout:write",
        ],
        permission_version=1,
        session_expires_at=datetime.now(UTC) + timedelta(hours=1),
    )


def test_image_processor_trims_and_scales_to_768_webp() -> None:
    raw = _make_png(size=(1600, 1000), transparent=True, box=(100, 100, 1500, 800))
    processed = process_plan_furniture_image(raw, "L型沙发_2800x1750x820.png")
    assert processed.trimmed is True
    assert processed.has_transparency is True
    assert max(processed.width_px, processed.height_px) == 768
    assert processed.width_px == 768
    assert processed.height_px == 384
    assert processed.hints.suggested_name == "L型沙发"
    assert processed.hints.detected_width_mm == 2800
    assert processed.hints.detected_depth_mm == 1750
    assert processed.hints.detected_height_mm == 820


def test_image_processor_rejects_opaque_and_non_image() -> None:
    opaque = _make_png(transparent=False)
    with pytest.raises(PlanFurnitureImageError) as exc_info:
        process_plan_furniture_image(opaque, "sofa.png")
    assert exc_info.value.code == "PLAN_FURNITURE_IMAGE_TRANSPARENCY_REQUIRED"

    empty = _make_png(transparent=True, empty=True)
    with pytest.raises(PlanFurnitureImageError) as exc_empty:
        process_plan_furniture_image(empty, "empty.png")
    assert exc_empty.value.code == "PLAN_FURNITURE_IMAGE_EMPTY"

    with pytest.raises(PlanFurnitureImageError) as exc_bad:
        process_plan_furniture_image(b"<svg></svg>", "bad.svg")
    assert exc_bad.value.code == "PLAN_FURNITURE_IMAGE_UNREADABLE"


def test_parse_file_name_hints() -> None:
    h = parse_file_name_hints("圆角餐桌 1800*900.webp")
    assert h.suggested_name == "圆角餐桌"
    assert h.detected_width_mm == 1800
    assert h.detected_depth_mm == 900
    assert h.detected_height_mm is None

    thin = parse_file_name_hints("装饰画 900x40x600.png")
    assert (thin.detected_width_mm, thin.detected_depth_mm) == (900, 40)
    assert thin.suggested_name == "装饰画"


@pytest.mark.parametrize("stem", ["书桌 120x60x75", "沙发 220x90", "衣柜 120x60x200"])
def test_parse_file_name_hints_ignores_centimetre_sizes(stem: str) -> None:
    hints = parse_file_name_hints(f"{stem}.png")
    assert hints.suggested_name == stem
    assert hints.detected_width_mm is None
    assert hints.detected_depth_mm is None
    assert hints.detected_height_mm is None


def test_plan_depth_allows_thin_items_but_width_does_not() -> None:
    assert PlanFurnitureUpdateRequest(depth_mm=10).depth_mm == 10
    for field, value in (("depth_mm", 9), ("width_mm", 99)):
        with pytest.raises(ValidationError):
            PlanFurnitureUpdateRequest(**{field: value})


@pytest.fixture()
def api_env() -> Generator[
    tuple[TestClient, sessionmaker[Session], _MemoryStorage, list[CurrentSubject]]
]:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    SessionTesting = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    storage = _MemoryStorage()
    current_subject_box = [_subject()]

    with SessionTesting() as db:
        for tid, code in ((DEFAULT_TENANT_ID, "default"), ("tenant-other", "other")):
            db.add(Tenant(id=tid, code=code, name=code, status="active"))
            db.add(
                TenantModuleAccess(
                    id=f"mod-{tid}",
                    tenant_id=tid,
                    module_code="render",
                    enabled=True,
                )
            )
        db.add(
            DesignAsset(
                id="asset-3d-active",
                tenant_id=DEFAULT_TENANT_ID,
                code="DA-SOFA01",
                name="意式 L 型沙发",
                semantic_category="sofa",
                applicable_room_type_codes_json=["living"],
                asset_kind="furniture",
                content_version="v1",
                status="active",
                quality_status="passed",
                width_mm=2800.0,
                depth_mm=1750.0,
                height_mm=820.0,
            )
        )
        db.commit()

    def override_db() -> Generator[Session]:
        db = SessionTesting()
        try:
            yield db
        finally:
            db.close()

    def override_service(db: Annotated[Session, Depends(override_db)]) -> PlanFurnitureService:
        return PlanFurnitureService(db, storage)

    def override_subject() -> CurrentSubject:
        return current_subject_box[0]

    app.dependency_overrides[get_db_session] = override_db
    app.dependency_overrides[pf_admin_router._service] = override_service
    app.dependency_overrides[require_subject] = override_subject
    app.dependency_overrides[get_current_user_id] = lambda: "miniapp-user-1"

    orig_build_storage = pf_miniapp_router.build_storage
    pf_miniapp_router.build_storage = lambda _settings: storage
    try:
        yield TestClient(app), SessionTesting, storage, current_subject_box
    finally:
        pf_miniapp_router.build_storage = orig_build_storage
        app.dependency_overrides.clear()
        Base.metadata.drop_all(bind=engine)
        engine.dispose()


def test_admin_crud_lifecycle_tenant_isolation_and_miniapp_catalog(
    api_env: tuple[TestClient, sessionmaker[Session], _MemoryStorage, list[CurrentSubject]],
) -> None:
    client, _session_factory, _storage, subject_box = api_env

    # 1. 上传图片并解析元数据
    png_bytes = _make_png(size=(400, 250), transparent=True, box=(40, 25, 360, 225))
    upload_resp = client.post(
        "/api/v1/admin/plan-furniture/image-uploads",
        files={"file": ("L型转角沙发_2800x1750.png", png_bytes, "image/png")},
    )
    assert upload_resp.status_code == 201, upload_resp.text
    uploaded = upload_resp.json()
    assert uploaded["trimmed"] is True
    assert uploaded["suggested_name"] == "L型转角沙发"
    assert uploaded["detected_width_mm"] == 2800
    assert uploaded["detected_depth_mm"] == 1750

    # 2. 创建草稿（关联 3D 资产 + 自由拉伸）
    create_resp = client.post(
        "/api/v1/admin/plan-furniture",
        json={
            "name": "L型转角沙发",
            "semantic_category": "sofa",
            "width_mm": 2800,
            "depth_mm": 1750,
            "height_mm": 820,
            "resize_mode": "free",
            "design_asset_id": "asset-3d-active",
            "image_object_path": uploaded["image_object_path"],
            "image_content_hash": uploaded["image_content_hash"],
            "image_byte_size": uploaded["image_byte_size"],
            "image_width_px": uploaded["image_width_px"],
            "image_height_px": uploaded["image_height_px"],
            "publish": False,
        },
    )
    assert create_resp.status_code == 201, create_resp.text
    created = create_resp.json()
    item_id = created["id"]
    assert created["status"] == "draft"
    assert created["space_group"] == "客厅"
    assert created["resize_mode"] == "free"
    assert created["preset_id"].startswith("custom:PF-")
    assert created["linked_asset"]["code"] == "DA-SOFA01"

    # 草稿不出现在小程序目录中（小程序目录默认包含已发布的 47 类内置家具）
    miniapp_before = client.get("/api/v1/plan-furniture-catalog")
    assert miniapp_before.status_code == 200
    before_items = miniapp_before.json()["items"]
    assert len(before_items) == 47
    assert all(item["source_kind"] == "builtin" for item in before_items)
    assert all(item["preset_id"] != created["preset_id"] for item in before_items)

    # 3. 发布后出现在管理端 published-catalog 和小程序目录中
    pub_resp = client.post(f"/api/v1/admin/plan-furniture/{item_id}/publish")
    assert pub_resp.status_code == 200
    assert pub_resp.json()["status"] == "active"

    miniapp_active = client.get("/api/v1/plan-furniture-catalog")
    assert miniapp_active.status_code == 200
    miniapp_items = miniapp_active.json()["items"]
    assert len(miniapp_items) == 48
    custom_in_miniapp = [i for i in miniapp_items if i["source_kind"] == "custom"]
    assert len(custom_in_miniapp) == 1
    assert custom_in_miniapp[0]["preset_id"] == created["preset_id"]
    assert custom_in_miniapp[0]["resize_mode"] == "free"

    # 4. 已发布禁止删除（409）
    del_active = client.delete(f"/api/v1/admin/plan-furniture/{item_id}")
    assert del_active.status_code == 409

    # 5. 跨租户访问返回 404（另一租户只看到自己的 29 条内置，不含默认租户自定义家具）
    subject_box[0] = _subject(tenant_id="tenant-other")
    cross_patch = client.patch(
        f"/api/v1/admin/plan-furniture/{item_id}",
        json={"name": "越权修改"},
    )
    assert cross_patch.status_code == 404
    cross_list = client.get("/api/v1/admin/plan-furniture", params={"source_kind": "custom"})
    assert cross_list.status_code == 200
    assert cross_list.json() == []

    # 6. 无发布权限直接 publish=True 返回 403
    subject_box[0] = _subject(
        tenant_id=DEFAULT_TENANT_ID,
        permissions=["design_asset:read", "design_asset:write"],
    )
    forbid_pub = client.post(
        "/api/v1/admin/plan-furniture",
        json={
            "name": "绿植",
            "semantic_category": "soft-decor",
            "width_mm": 600,
            "depth_mm": 600,
            "height_mm": 1200,
            "resize_mode": "proportional",
            "image_object_path": uploaded["image_object_path"],
            "image_content_hash": uploaded["image_content_hash"],
            "image_byte_size": uploaded["image_byte_size"],
            "image_width_px": uploaded["image_width_px"],
            "image_height_px": uploaded["image_height_px"],
            "publish": True,
        },
    )
    assert forbid_pub.status_code == 403

    # 7. 恢复完整权限：下线后可软删除
    subject_box[0] = _subject(tenant_id=DEFAULT_TENANT_ID)
    retire_resp = client.post(f"/api/v1/admin/plan-furniture/{item_id}/retire")
    assert retire_resp.status_code == 200
    assert retire_resp.json()["status"] == "retired"

    del_resp = client.delete(f"/api/v1/admin/plan-furniture/{item_id}")
    assert del_resp.status_code == 204
    assert client.get("/api/v1/admin/plan-furniture", params={"source_kind": "custom"}).json() == []


def test_builtin_plan_furniture_sync_edit_override_restore_and_protections(
    api_env: tuple[TestClient, sessionmaker[Session], _MemoryStorage, list[CurrentSubject]],
) -> None:
    client, _session_factory, _storage, _subject_box = api_env

    # 首次查询自动幂等同步 47 类内置家具（含地毯、窗帘、墙饰与目录新增品类）
    items = client.get("/api/v1/admin/plan-furniture", params={"source_kind": "builtin"}).json()
    assert len(items) == 47
    sofa = next(i for i in items if i["semantic_category"] == "sofa")
    assert sofa["code"] == "BUILTIN-SOFA"
    assert sofa["preset_id"] == "sofa-1"
    assert sofa["has_custom_image"] is False
    assert sofa["image_url"] is None
    assert any(i["semantic_category"] == "rug" for i in items)
    wall_items = {i["semantic_category"]: i for i in items if i["space_group"] == "墙面装饰"}
    assert set(wall_items) == {
        "wall-art", "wall-mirror", "wall-tv", "wall-shelf", "wall-lamp", "wall-air-conditioner",
    }
    assert wall_items["wall-mirror"]["depth_mm"] == 30

    # 内置家具禁止删除（即使先下线也返回 409）
    assert client.post(f"/api/v1/admin/plan-furniture/{sofa['id']}/retire").status_code == 200
    assert client.delete(f"/api/v1/admin/plan-furniture/{sofa['id']}").status_code == 409
    # 下线后小程序目录只剩 46 条
    assert len(client.get("/api/v1/plan-furniture-catalog").json()["items"]) == 46
    # 重新发布
    assert client.post(f"/api/v1/admin/plan-furniture/{sofa['id']}/publish").status_code == 200

    # 内置家具禁止修改语义类别
    bad_cat = client.patch(
        f"/api/v1/admin/plan-furniture/{sofa['id']}",
        json={"semantic_category": "bed"},
    )
    assert bad_cat.status_code == 409

    # 支持改名、改拉伸方式、绑定 3D 资产并上传覆盖图
    png_bytes = _make_png(size=(300, 150), transparent=True, box=(20, 10, 280, 140))
    uploaded = client.post(
        "/api/v1/admin/plan-furniture/image-uploads",
        files={"file": ("覆盖沙发.png", png_bytes, "image/png")},
    ).json()
    updated = client.patch(
        f"/api/v1/admin/plan-furniture/{sofa['id']}",
        json={
            "name": "标准意式沙发",
            "resize_mode": "free",
            "design_asset_id": "asset-3d-active",
            "image_object_path": uploaded["image_object_path"],
            "image_content_hash": uploaded["image_content_hash"],
            "image_byte_size": uploaded["image_byte_size"],
            "image_width_px": uploaded["image_width_px"],
            "image_height_px": uploaded["image_height_px"],
        },
    )
    assert updated.status_code == 200, updated.text
    u_data = updated.json()
    assert u_data["name"] == "标准意式沙发"
    assert u_data["resize_mode"] == "free"
    assert u_data["has_custom_image"] is True
    assert u_data["linked_asset"]["code"] == "DA-SOFA01"

    # 清空 image_object_path 恢复默认参数化线稿
    restored = client.patch(
        f"/api/v1/admin/plan-furniture/{sofa['id']}",
        json={"image_object_path": None},
    )
    assert restored.status_code == 200
    assert restored.json()["has_custom_image"] is False
    assert restored.json()["image_url"] is None
    # 再次查询幂等，绝不覆盖运营已改过的名称与 3D 绑定
    again = client.get("/api/v1/admin/plan-furniture", params={"source_kind": "builtin"}).json()
    sofa_again = next(i for i in again if i["semantic_category"] == "sofa")
    assert sofa_again["name"] == "标准意式沙发"
    assert sofa_again["design_asset_id"] == "asset-3d-active"


def test_published_catalog_returns_linked_3d_model_glb_url(
    api_env: tuple[TestClient, sessionmaker[Session], _MemoryStorage, list[CurrentSubject]],
) -> None:
    from app.domains.design_assets.artifact_profiles import derivation_profile_hash
    from app.domains.design_assets.models import (
        DesignAssetArtifact,
        DesignAssetDerivationJob,
        DesignAssetVersion,
    )

    client, session_factory, _storage, _subject_box = api_env

    # 为 asset-3d-active 构造版本、成功派生任务和 preview_lod1 / preview_lod2 GLB 工件
    with session_factory() as db:
        asset = db.get(DesignAsset, "asset-3d-active")
        assert asset is not None
        version = DesignAssetVersion(
            id="ver-sofa-1",
            tenant_id=DEFAULT_TENANT_ID,
            design_asset_id=asset.id,
            content_version="v1",
            status="active",
            source_format="glb",
            source_object_path="assets/source/sofa.glb",
            source_content_hash="a" * 64,
            source_byte_size=1024,
        )
        job = DesignAssetDerivationJob(
            id="job-sofa-1",
            tenant_id=DEFAULT_TENANT_ID,
            design_asset_id=asset.id,
            design_asset_version_id=version.id,
            status="completed",
            current_stage="done",
            source_object_path="assets/source/sofa.glb",
            source_content_hash="a" * 64,
            profile_version="v1",
            profile_hash=derivation_profile_hash(),
            idempotency_key="idem-sofa-1",
        )
        lod1 = DesignAssetArtifact(
            id="art-lod1",
            tenant_id=DEFAULT_TENANT_ID,
            design_asset_id=asset.id,
            design_asset_version_id=version.id,
            derivation_job_id=job.id,
            purpose="preview_lod1",
            variant="default",
            format="glb",
            mime_type="model/gltf-binary",
            object_path="assets/derived/sofa-lod1.glb",
            content_hash="b" * 64,
            byte_size=512,
            profile_version="v1",
            profile_hash=derivation_profile_hash(),
            quality_status="passed",
        )
        lod2 = DesignAssetArtifact(
            id="art-lod2",
            tenant_id=DEFAULT_TENANT_ID,
            design_asset_id=asset.id,
            design_asset_version_id=version.id,
            derivation_job_id=job.id,
            purpose="preview_lod2",
            variant="default",
            format="glb",
            mime_type="model/gltf-binary",
            object_path="assets/derived/sofa-lod2.glb",
            content_hash="c" * 64,
            byte_size=256,
            profile_version="v1",
            profile_hash=derivation_profile_hash(),
            quality_status="passed",
        )
        db.add_all([version, job, lod1, lod2])
        asset.active_version_id = version.id
        db.commit()

    items = client.get("/api/v1/admin/plan-furniture", params={"source_kind": "builtin"}).json()
    sofa = next(i for i in items if i["semantic_category"] == "sofa")
    patch_resp = client.patch(
        f"/api/v1/admin/plan-furniture/{sofa['id']}",
        json={"design_asset_id": "asset-3d-active"},
    )
    assert patch_resp.status_code == 200, patch_resp.text

    catalog_resp = client.get("/api/v1/admin/plan-furniture/published-catalog")
    assert catalog_resp.status_code == 200, catalog_resp.text
    catalog_body = catalog_resp.json()
    catalog_items = catalog_body["items"]
    sofa_entry = next(i for i in catalog_items if i["semantic_category"] == "sofa")
    bed_entry = next(i for i in catalog_items if i["semantic_category"] == "bed")
    # 优先下发更轻量的 preview_lod2 GLB
    assert sofa_entry["model_glb_url"].startswith(
        "https://storage.test/assets/derived/sofa-lod2.glb"
    )
    assert bed_entry["model_glb_url"] is None

    # 3D 家具库列表 assets_3d 包含已激活且具备 GLB 的资产
    assets_3d = catalog_body["assets_3d"]
    assert len(assets_3d) == 1
    assert assets_3d[0]["id"] == "asset-3d-active"
    assert assets_3d[0]["code"] == "DA-SOFA01"
    assert assets_3d[0]["layout_category"] == "sofa"
    assert assets_3d[0]["replace_category"] == "sofa"
    assert assets_3d[0]["width_mm"] == 2800
    assert assets_3d[0]["model_glb_url"].startswith(
        "https://storage.test/assets/derived/sofa-lod2.glb"
    )

    # 相近类别可用于更换；灯具没有对应的编辑器类别
    from app.domains.plan_furniture.service import resolve_replace_categories

    with session_factory() as db:
        assert resolve_replace_categories(
            db,
            tenant_id=DEFAULT_TENANT_ID,
            asset_categories=["sofa", "dining_chair", "armchair", "floor_lamp", "unknown"],
        ) == {"sofa": "sofa", "dining_chair": "chair", "armchair": "lounge-chair"}

    # resolve_custom_asset_bindings 同时支持 asset:<id> 显式绑定
    from app.domains.plan_furniture.service import resolve_custom_asset_bindings

    with session_factory() as db:
        resolved = resolve_custom_asset_bindings(
            db,
            tenant_id=DEFAULT_TENANT_ID,
            preset_ids=["asset:asset-3d-active", "asset:non-existent"],
        )
        assert resolved == {"asset:asset-3d-active": "asset-3d-active"}

        # 当通用存储与 3D 模型专用存储分离时，3D 模型链接走 design_model_storage
        class _ModelStorage(_MemoryStorage):
            def signed_url(self, path: str, expires_seconds: int) -> str:
                return f"http://127.0.0.1:9000/wangjia-design-models/{path}"

        svc = PlanFurnitureService(db, _storage, design_model_storage=_ModelStorage())
        split_catalog = svc.list_published_catalog(tenant_id=DEFAULT_TENANT_ID)
        split_sofa = next(i for i in split_catalog.items if i.semantic_category == "sofa")
        assert split_sofa.model_glb_url == (
            "http://127.0.0.1:9000/wangjia-design-models/assets/derived/sofa-lod2.glb"
        )
        assert split_catalog.assets_3d[0].model_glb_url == (
            "http://127.0.0.1:9000/wangjia-design-models/assets/derived/sofa-lod2.glb"
        )
