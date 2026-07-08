from decimal import Decimal
from uuid import uuid4

from sqlalchemy.orm import Session

from app.core.logging import log_event
from app.core.storage import Storage
from app.core.tenancy import DEFAULT_TENANT_ID
from app.db import models as db_models
from app.domains.floorplans.schemas import (
    CreateSnapshotRequest,
    CreateSnapshotResponse,
    FloorPlanAreaCatalog,
    FloorPlanCommunitySearchResult,
    FloorPlanSearchResult,
    FloorPlanSnapshot,
    FurnitureItemView,
    RoomLayoutView,
    SaveLayoutOverrideRequest,
    StructureLayoutResponse,
    StructureSnapshot,
)
from app.domains.rendering.control_maps import SpatialModelBuilder
from app.domains.rendering.furniture_layout import (
    SCHEMA_VERSION,
    FurnitureItem,
    LayoutViolation,
    layout_structure_hash,
    solve_room_layout,
    validate_layout,
)
from app.domains.rendering.structure_validation import structure_snapshot_source
from app.integrations.kujiale.base import KujialeAdapter
from app.integrations.kujiale.cache import KujialeCache
from app.integrations.kujiale.schemas import (
    KujialeFloorPlan,
    KujialeFloorPlanDetail,
    KujialeStructureMesh,
)


class FloorPlanNotFoundError(Exception):
    pass


class StructureResolutionError(Exception):
    pass


class LayoutValidationError(Exception):
    """用户布局非法(出界/压门/重叠)。携带结构化违规供前端定位到具体家具。"""

    def __init__(self, violations: list[LayoutViolation]) -> None:
        self.violations = violations
        super().__init__(f"{len(violations)} 处布局非法")


class LayoutRevisionConflictError(Exception):
    """乐观锁冲突:客户端持有的版本与服务端当前版本不一致(并发覆盖)。"""

    def __init__(self, expected: int, actual: int) -> None:
        self.expected = expected
        self.actual = actual
        super().__init__(f"布局版本冲突:客户端 {expected},服务端 {actual}")


def _view_to_item(view: FurnitureItemView) -> FurnitureItem:
    return FurnitureItem(
        slot_id=view.slot_id, name=view.name, role=view.role,
        x_mm=view.x_mm, y_mm=view.y_mm, width_mm=view.width_mm,
        depth_mm=view.depth_mm, height_mm=view.height_mm,
        orientation_deg=view.orientation_deg,
    )


class FloorPlanService:
    def __init__(
        self,
        db_session: Session,
        adapter: KujialeAdapter,
        cache: KujialeCache,
        storage: Storage | None = None,
    ) -> None:
        self.db_session = db_session
        self.adapter = adapter
        self.cache = cache
        self.storage = storage

    def search_floorplans(
        self,
        city: str | None = None,
        community: str | None = None,
        keyword: str | None = None,
        area_id: int | None = None,
        community_id: str | None = None,
        spec_type: int | None = None,
        area_type: int | None = None,
        start: int = 0,
        num: int = 20,
    ) -> list[FloorPlanSearchResult]:
        if community_id:
            cached = self.cache.get_floorplans_by_community(community_id)
            if cached:
                return [self._to_search_result(fp) for fp in cached]

        floorplans = self.adapter.search_floorplans(
            city=city,
            community=community,
            keyword=keyword,
            area_id=area_id,
            community_id=community_id,
            spec_type=spec_type,
            area_type=area_type,
            start=start,
            num=num,
        )
        if floorplans:
            self.cache.save_floorplans(floorplans)
        return [self._to_search_result(floorplan) for floorplan in floorplans]

    def create_snapshots(
        self,
        plan_id: str,
        plan_metadata: CreateSnapshotRequest | None = None,
    ) -> CreateSnapshotResponse:
        floorplan = self._resolve_floorplan(plan_id, plan_metadata)
        mesh = self._resolve_structure(plan_id)

        floorplan_raw_url = floorplan.raw_snapshot_url
        mesh_raw_url = mesh.raw_snapshot_url
        if self.storage is not None:
            floorplan_raw_url = self.storage.put_json(
                f"kujiale/floorplans/{plan_id}/raw.json",
                floorplan.model_dump(mode="json"),
            ).url
            mesh_raw_url = self.storage.put_json(
                f"kujiale/floorplans/{plan_id}/mesh.json",
                mesh.model_dump(mode="json"),
            ).url

        floorplan_row = db_models.FloorPlanSnapshot(
            id=str(uuid4()),
            source_plan_id=floorplan.plan_id,
            city=floorplan.city,
            community_name=floorplan.community_name,
            name=floorplan.name,
            area_square_meters=Decimal(str(floorplan.area_square_meters)),
            room_summary=floorplan.room_summary,
            raw_snapshot_url=floorplan_raw_url,
        )
        structure_row = db_models.StructureSnapshot(
            id=str(uuid4()),
            floor_plan_snapshot_id=floorplan_row.id,
            rooms=mesh.roomInfoList,
            walls=mesh.wallProfile,
            openings=mesh.holeInfoList,
            element_mesh_summary=mesh.elementMeshInfoList,
            raw_snapshot_url=mesh_raw_url,
        )

        self.db_session.add(floorplan_row)
        self.db_session.add(structure_row)
        self.db_session.commit()
        self.db_session.refresh(floorplan_row)
        self.db_session.refresh(structure_row)

        return CreateSnapshotResponse(
            floor_plan_snapshot=self._to_floorplan_snapshot(floorplan_row),
            structure_snapshot=self._to_structure_snapshot(structure_row),
        )

    def list_areas(self) -> FloorPlanAreaCatalog:
        return self.adapter.list_areas()

    def search_communities(
        self, area_id: int, keyword: str
    ) -> list[FloorPlanCommunitySearchResult]:
        cached = self.cache.get_communities(area_id, keyword)
        if cached:
            return cached
        results = self.adapter.search_communities(area_id=area_id, keyword=keyword)
        if results:
            self.cache.save_communities(results)
        return results

    def _resolve_floorplan(
        self, plan_id: str, plan_metadata: CreateSnapshotRequest | None
    ) -> KujialeFloorPlanDetail:
        try:
            return self.adapter.get_floorplan(plan_id)
        except (KeyError, Exception) as error:
            if plan_metadata is None:
                self.db_session.rollback()
                raise FloorPlanNotFoundError(plan_id) from error
            log_event(
                "floorplan.get_floorplan.fallback_to_metadata",
                plan_id=plan_id,
                reason=str(error),
            )
            return KujialeFloorPlanDetail(
                plan_id=plan_id,
                city=plan_metadata.city,
                community_name=plan_metadata.community_name,
                name=plan_metadata.name,
                area_square_meters=plan_metadata.area_square_meters,
                room_summary=plan_metadata.room_summary,
                thumbnail_url=plan_metadata.thumbnail_url,
                community_id=plan_metadata.community_id,
                province=plan_metadata.province,
            )

    def _resolve_structure(self, plan_id: str) -> KujialeStructureMesh:
        # Layer 1: local structure cache
        cached = self.cache.get_structure(plan_id)
        if cached:
            return cached

        # Layer 2: local design_id → call structure API directly
        design_id = self.cache.get_design_id(plan_id)
        if design_id:
            try:
                mesh = self.adapter.get_structure_mesh(design_id)
                self.cache.save_structure(plan_id, mesh)
                return mesh
            except Exception:
                pass

        # Layer 3: create_design → get structure → save both
        try:
            design_id = self.adapter.create_design(plan_id)
            self.cache.save_design_id(plan_id, design_id)
            mesh = self.adapter.get_structure_mesh(design_id)
            self.cache.save_structure(plan_id, mesh)
            return mesh
        except Exception as error:
            log_event(
                "floorplan.resolve_structure.failed",
                plan_id=plan_id,
                reason=str(error),
            )
            raise StructureResolutionError(
                f"无法获取户型 {plan_id} 的结构数据，请稍后重试"
            ) from error

    def _to_search_result(self, floorplan: KujialeFloorPlan) -> FloorPlanSearchResult:
        return FloorPlanSearchResult(
            plan_id=floorplan.plan_id,
            city=floorplan.city,
            community_name=floorplan.community_name,
            name=floorplan.name,
            area_square_meters=floorplan.area_square_meters,
            room_summary=floorplan.room_summary,
            thumbnail_url=floorplan.thumbnail_url,
            community_id=floorplan.community_id,
            province=floorplan.province,
        )

    def _to_floorplan_snapshot(
        self,
        floorplan: db_models.FloorPlanSnapshot,
    ) -> FloorPlanSnapshot:
        return FloorPlanSnapshot(
            id=floorplan.id,
            source_plan_id=floorplan.source_plan_id,
            city=floorplan.city,
            community_name=floorplan.community_name,
            name=floorplan.name,
            area_square_meters=float(floorplan.area_square_meters),
            room_summary=floorplan.room_summary,
            raw_snapshot_url=floorplan.raw_snapshot_url,
        )

    def get_structure_layout(
        self,
        snapshot_id: str,
        user_id: str | None = None,
        tenant_id: str = DEFAULT_TENANT_ID,
    ) -> StructureLayoutResponse:
        """LI-1/LI-2 布局读取:结构快照 → 求解器几何布局,叠加用户覆盖(钉住重排)。

        资源身份用结构快照。无覆盖时求解器确定性(同快照恒同布局);有覆盖且结构指纹
        匹配则用户钉住件不动、其余绕开重排;快照结构变更致覆盖失效则回退求解器布局并
        标记 override_stale(不静默套用旧摆位)。
        """
        row = self.db_session.get(db_models.StructureSnapshot, snapshot_id)
        if row is None:
            raise FloorPlanNotFoundError(snapshot_id)
        source = structure_snapshot_source(row)
        model = SpatialModelBuilder().build(source)
        structure_hash = layout_structure_hash(source)

        override = self._load_override(snapshot_id, user_id, tenant_id)
        override_stale = False
        revision = 0
        fixed_by_room: dict[str, list[FurnitureItem]] = {}
        if override is not None:
            if override.structure_hash == structure_hash:
                revision = override.layout_revision
                fixed_by_room = self._rebuild_fixed(override.overrides)
            else:
                override_stale = True  # 结构变更,旧覆盖失效 → 回退求解器布局

        rooms: list[RoomLayoutView] = []
        for room in model.rooms:
            if len(room.polygon) < 3:
                continue
            layout = solve_room_layout(
                room, structure_hash,
                room_label=room.name or room.room_type,
                openings=model.openings,
                fixed_items=fixed_by_room.get(room.id),
            )
            rooms.append(RoomLayoutView(
                room_id=room.id,
                room_label=room.name or room.room_type,
                origin_world_x=layout.origin_world_x,
                origin_world_y=layout.origin_world_y,
                items=[FurnitureItemView(**item.to_dict()) for item in layout.items],
                skipped=layout.skipped,
            ))
        return StructureLayoutResponse(
            structure_snapshot_id=snapshot_id, structure_hash=structure_hash,
            schema_version=SCHEMA_VERSION, rooms=rooms,
            layout_revision=revision, override_stale=override_stale,
        )

    def save_layout_override(
        self,
        snapshot_id: str,
        user_id: str,
        request: SaveLayoutOverrideRequest,
        tenant_id: str = DEFAULT_TENANT_ID,
    ) -> StructureLayoutResponse:
        """LI-2 保存用户布局覆盖:逐房校验(非法→LayoutValidationError)→ 乐观锁 upsert
        (版本不匹配→LayoutRevisionConflictError)→ 返回钉住重排后的完整布局。
        """
        row = self.db_session.get(db_models.StructureSnapshot, snapshot_id)
        if row is None:
            raise FloorPlanNotFoundError(snapshot_id)
        source = structure_snapshot_source(row)
        model = SpatialModelBuilder().build(source)
        structure_hash = layout_structure_hash(source)
        rooms_by_id = {r.id: r for r in model.rooms}

        violations: list[LayoutViolation] = []
        overrides_payload: dict[str, list[dict]] = {}
        for room_ov in request.rooms:
            room = rooms_by_id.get(room_ov.room_id)
            if room is None or len(room.polygon) < 3:
                continue  # 忽略未知/退化房
            items = [_view_to_item(it) for it in room_ov.items]
            violations.extend(validate_layout(items, room, openings=model.openings))
            overrides_payload[room_ov.room_id] = [it.model_dump() for it in room_ov.items]
        if violations:
            raise LayoutValidationError(violations)

        existing = self._load_override(snapshot_id, user_id, tenant_id)
        if existing is None:
            if request.expected_revision != 0:
                raise LayoutRevisionConflictError(request.expected_revision, 0)
            self.db_session.add(db_models.FurnitureLayoutOverride(
                id=str(uuid4()), tenant_id=tenant_id, user_id=user_id,
                structure_snapshot_id=snapshot_id, structure_hash=structure_hash,
                layout_revision=1, overrides=overrides_payload,
            ))
        else:
            if existing.layout_revision != request.expected_revision:
                raise LayoutRevisionConflictError(
                    request.expected_revision, existing.layout_revision
                )
            existing.overrides = overrides_payload
            existing.structure_hash = structure_hash
            existing.layout_revision += 1
        self.db_session.commit()
        log_event(
            "floorplan.layout_override.saved",
            snapshot_id=snapshot_id, user_id=user_id, rooms=len(overrides_payload),
        )
        return self.get_structure_layout(snapshot_id, user_id=user_id, tenant_id=tenant_id)

    def _load_override(
        self, snapshot_id: str, user_id: str | None, tenant_id: str
    ) -> db_models.FurnitureLayoutOverride | None:
        if not user_id:
            return None
        return (
            self.db_session.query(db_models.FurnitureLayoutOverride)
            .filter_by(
                tenant_id=tenant_id, user_id=user_id,
                structure_snapshot_id=snapshot_id,
            )
            .one_or_none()
        )

    @staticmethod
    def _rebuild_fixed(overrides: dict) -> dict[str, list[FurnitureItem]]:
        return {
            room_id: [
                FurnitureItem(
                    slot_id=it["slot_id"], name=it["name"], role=it["role"],
                    x_mm=it["x_mm"], y_mm=it["y_mm"], width_mm=it["width_mm"],
                    depth_mm=it["depth_mm"], height_mm=it["height_mm"],
                    orientation_deg=it["orientation_deg"],
                )
                for it in items
            ]
            for room_id, items in (overrides or {}).items()
        }

    def _to_structure_snapshot(
        self,
        structure: db_models.StructureSnapshot,
    ) -> StructureSnapshot:
        return StructureSnapshot(
            id=structure.id,
            floor_plan_snapshot_id=structure.floor_plan_snapshot_id,
            rooms=structure.rooms,
            walls=structure.walls,
            openings=structure.openings,
            element_mesh_summary=structure.element_mesh_summary,
            raw_snapshot_url=structure.raw_snapshot_url,
        )
