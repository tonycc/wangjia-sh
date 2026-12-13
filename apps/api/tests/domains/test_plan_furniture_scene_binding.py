"""自定义 2D 家具在 AI 出图绑定与 3D 预览模型选择中的显式钉定与回退测试。"""

from __future__ import annotations

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.tenancy import DEFAULT_TENANT_ID
from app.db.base import Base
from app.domains.design_assets import constants as DA
from app.domains.design_assets.artifact_profiles import (
    DERIVATION_PROFILE_VERSION,
    derivation_profile_hash,
)
from app.domains.design_assets.models import DesignAssetArtifact, DesignAssetDerivationJob
from app.domains.plan_documents.schemas import (
    PlanDocument,
    PlanFurniture,
    PlanPoint,
    PlanRoom,
    PlanSource,
    PlanWall,
)
from app.domains.plan_furniture.models import PlanFurnitureItem
from app.domains.plan_furniture.service import (
    resolve_builtin_asset_bindings,
    resolve_custom_asset_bindings,
)
from app.domains.rendering.control_maps import Point2D, RoomGeometry
from app.domains.rendering.layout_model import FurnitureItem, FurnitureLayout
from app.domains.scenes.document_layout import document_room_layout
from app.domains.scenes.plan_assets import PreviewItem, bind_layout_assets, select_preview_models
from tests.domains.design_assets._ready_asset import seed_ready_asset


def _seed_bindable_asset(
    db: Session,
    *,
    asset_id: str,
    code: str,
    width_mm: float,
    depth_mm: float,
    height_mm: float,
):
    asset = seed_ready_asset(
        db,
        tenant_id=DEFAULT_TENANT_ID,
        asset_id=asset_id,
        code=code,
        semantic_category="sofa",
        width_mm=width_mm,
        depth_mm=depth_mm,
        height_mm=height_mm,
        with_optional=True,
    )
    job = db.get(DesignAssetDerivationJob, f"job-{asset_id}")
    assert job is not None
    job.result_manifest_json = {"toolchain": {"converter_version": "fbx-obj-derivation-v8"}}
    db.add(
        DesignAssetArtifact(
            id=f"artifact-{asset_id}-ai_control",
            tenant_id=DEFAULT_TENANT_ID,
            design_asset_id=asset.id,
            design_asset_version_id=f"version-{asset_id}",
            derivation_job_id=job.id,
            purpose="ai_control",
            variant="default",
            format="glb",
            object_path=f"assets/{asset_id}/ai_control.glb",
            mime_type="model/gltf-binary",
            content_hash="c" * 64,
            byte_size=4096,
            profile_version=DERIVATION_PROFILE_VERSION,
            profile_hash=derivation_profile_hash(),
            quality_status=DA.QUALITY_STATUS_PASSED,
        )
    )
    db.flush()
    return asset


def _session() -> Session:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    return sessionmaker(bind=engine, autoflush=False, autocommit=False)()


def test_soft_decor_skipped_and_custom_binding_propagated_in_document_layout() -> None:
    doc = PlanDocument(
        schemaVersion=1,
        catalogVersion="1",
        generatorVersion="1",
        name="测试户型",
        source=PlanSource(
            kujialePlanId="plan-1",
            structureSnapshotId="00000000-0000-0000-0000-000000000001",
        ),
        nodes={"n1": PlanPoint(x=0, y=0), "n2": PlanPoint(x=4000, y=0)},
        walls={
            "w1": PlanWall(
                a="n1", b="n2", thickness=120, bottom=0, top=2800, structure="partition"
            )
        },
        openings={},
        structuralElements={},
        rooms={
            "r1": PlanRoom(
                type="living",
                name="客厅",
                floorMaterialId="wood",
                anchor=PlanPoint(x=2000, y=1500),
            )
        },
        furniture={
            "f1": PlanFurniture(
                categoryId="sofa",
                presetId="custom:PF-SOFA01",
                x=2000,
                y=1500,
                rotation=0,
                width=2400,
                depth=950,
                height=850,
                locked=False,
                origin="user",
            ),
            "f2": PlanFurniture(
                categoryId="soft-decor",
                presetId="custom:PF-PLANT1",
                x=1000,
                y=1000,
                rotation=0,
                width=600,
                depth=600,
                height=1200,
                locked=False,
                origin="user",
            ),
        },
        measurements={},
    )
    room = RoomGeometry(
        id="r1",
        name="客厅",
        room_type="living",
        area=12.0,
        polygon=[
            Point2D(0, 0),
            Point2D(4000, 0),
            Point2D(4000, 3000),
            Point2D(0, 3000),
        ],
    )
    layout = document_room_layout(
        doc,
        room,
        structure_hash="hash-1",
        custom_asset_bindings={"custom:PF-SOFA01": "asset-explicit-1"},
    )
    assert len(layout.items) == 1
    assert layout.items[0].asset_id == "asset-explicit-1"
    assert "soft-decor" in layout.skipped


def test_bind_layout_assets_prefers_explicit_asset_and_falls_back_when_retired() -> None:
    db = _session()
    try:
        # 通用资产 A（尺寸误差更小）与显式绑定资产 B（尺寸略大但在安全比例内）
        asset_auto = _seed_bindable_asset(
            db,
            asset_id="asset-auto-a",
            code="DA-AUTO-A",
            width_mm=2400,
            depth_mm=950,
            height_mm=850,
        )
        asset_explicit = _seed_bindable_asset(
            db,
            asset_id="asset-explicit-b",
            code="DA-EXPLICIT-B",
            width_mm=2600,
            depth_mm=1000,
            height_mm=860,
        )
        db.add(
            PlanFurnitureItem(
                id="pf-sofa-1",
                tenant_id=DEFAULT_TENANT_ID,
                code="PF-SOFA01",
                name="自定义沙发",
                semantic_category="sofa",
                space_group="客厅",
                width_mm=2400,
                depth_mm=950,
                height_mm=850,
                resize_mode="proportional",
                design_asset_id=asset_explicit.id,
                image_object_path=f"plan-furniture/{DEFAULT_TENANT_ID}/hash.webp",
                image_content_hash="a" * 64,
                image_byte_size=1234,
                image_width_px=512,
                image_height_px=256,
                status="active",
            )
        )
        db.commit()

        bindings_map = resolve_custom_asset_bindings(
            db, tenant_id=DEFAULT_TENANT_ID, preset_ids=["custom:PF-SOFA01"]
        )
        assert bindings_map == {"custom:PF-SOFA01": asset_explicit.id}

        item = FurnitureItem(
            slot_id="r1:f1",
            name="沙发",
            role="primary",
            x_mm=1500,
            y_mm=1500,
            width_mm=2400,
            depth_mm=950,
            height_mm=850,
            orientation_deg=90.0,
            asset_id=asset_explicit.id,
            required_category="sofa",
        )
        layout = FurnitureLayout(
            room_id="r1",
            items=[item],
            structure_hash="h1",
            origin_world_x=0.0,
            origin_world_y=0.0,
        )

        # 显式资产上架时，即使 asset_auto 尺寸误差更小，也必须优先绑定 asset_explicit
        bound = bind_layout_assets(
            db,
            tenant_id=DEFAULT_TENANT_ID,
            style_template_id="style-1",
            room_type_code="living",
            layout=layout,
        )
        assert bound["r1:f1"].asset_id == asset_explicit.id

        # 小程序 3D 预览同理优先绑定显式资产
        preview_selected = select_preview_models(
            db,
            tenant_id=DEFAULT_TENANT_ID,
            style_template_id="style-1",
            items=[
                PreviewItem(
                    key="k1",
                    required_category="sofa",
                    width_mm=2400,
                    depth_mm=950,
                    height_mm=850,
                    room_type_code="living",
                    asset_id=asset_explicit.id,
                )
            ],
        )
        assert preview_selected["k1"][0].id == asset_explicit.id

        # 显式资产下架后平滑回退到 asset_auto
        asset_explicit.status = DA.ASSET_STATUS_RETIRED
        db.commit()
        bound_fallback = bind_layout_assets(
            db,
            tenant_id=DEFAULT_TENANT_ID,
            style_template_id="style-1",
            room_type_code="living",
            layout=layout,
        )
        assert bound_fallback["r1:f1"].asset_id == asset_auto.id
    finally:
        db.close()


def test_builtin_furniture_3d_binding_propagates_to_document_layout() -> None:
    db = _session()
    try:
        asset_builtin = _seed_bindable_asset(
            db,
            asset_id="asset-builtin-sofa",
            code="DA-BUILTIN-SOFA",
            width_mm=2400,
            depth_mm=950,
            height_mm=850,
        )
        db.add(
            PlanFurnitureItem(
                id="pf-builtin-sofa",
                tenant_id=DEFAULT_TENANT_ID,
                code="BUILTIN-SOFA",
                name="沙发",
                semantic_category="sofa",
                space_group="客厅",
                source_kind="builtin",
                width_mm=2400,
                depth_mm=950,
                height_mm=850,
                resize_mode="proportional",
                design_asset_id=asset_builtin.id,
                status="active",
            )
        )
        db.commit()

        builtin_map = resolve_builtin_asset_bindings(
            db, tenant_id=DEFAULT_TENANT_ID, categories=["sofa"]
        )
        assert builtin_map == {"sofa": asset_builtin.id}

        doc = PlanDocument(
            schemaVersion=1,
            catalogVersion="1",
            generatorVersion="1",
            name="测试户型",
            source=PlanSource(
                kujialePlanId="plan-1",
                structureSnapshotId="00000000-0000-0000-0000-000000000001",
            ),
            nodes={"n1": PlanPoint(x=0, y=0), "n2": PlanPoint(x=4000, y=0)},
            walls={
                "w1": PlanWall(
                    a="n1", b="n2", thickness=120, bottom=0, top=2800, structure="partition"
                )
            },
            openings={},
            structuralElements={},
            rooms={
                "r1": PlanRoom(
                    type="living",
                    name="客厅",
                    floorMaterialId="wood",
                    anchor=PlanPoint(x=2000, y=1500),
                )
            },
            furniture={
                "f1": PlanFurniture(
                    categoryId="sofa",
                    presetId="sofa-1",
                    x=2000,
                    y=1500,
                    rotation=0,
                    width=2400,
                    depth=950,
                    height=850,
                    locked=False,
                    origin="auto",
                ),
            },
            measurements={},
        )
        room = RoomGeometry(
            id="r1",
            name="客厅",
            room_type="living",
            area=12.0,
            polygon=[
                Point2D(0, 0),
                Point2D(4000, 0),
                Point2D(4000, 3000),
                Point2D(0, 3000),
            ],
        )
        layout = document_room_layout(
            doc,
            room,
            structure_hash="hash-1",
            builtin_asset_bindings=builtin_map,
        )
        assert layout.items[0].asset_id == asset_builtin.id
    finally:
        db.close()
