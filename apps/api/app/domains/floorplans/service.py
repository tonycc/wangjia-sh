import math
import time
from copy import deepcopy
from decimal import ROUND_HALF_UP, Decimal
from uuid import uuid4

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from app.core.logging import log_event
from app.core.storage import Storage
from app.core.tenancy import DEFAULT_TENANT_ID
from app.db import models as db_models
from app.domains.floorplans.schemas import (
    ApplyWallEditsResponse,
    CreateSnapshotRequest,
    CreateSnapshotResponse,
    FloorPlanAreaCatalog,
    FloorPlanCommunitySearchResult,
    FloorPlanSearchResponse,
    FloorPlanSearchResult,
    FloorPlanSnapshot,
    FurnitureItemView,
    LayoutAssetBinding,
    LayoutAssetLod,
    LayoutSkippedItemView,
    RoomLayoutFailureView,
    RoomLayoutView,
    SaveLayoutOverrideRequest,
    StructureLayoutResponse,
    StructureLayoutVersion,
    StructureSnapshot,
    WallEditCapabilitiesResponse,
    WallEditCapability,
)
from app.domains.floorplans.wall_editing import (
    WallEditConflictError,
    WallEditValidationError,
    apply_wall_edit_operations,
    build_wall_edit_capabilities,
)
from app.domains.rendering.control_maps import SpatialModelBuilder
from app.domains.rendering.cp_sat_layout import (
    LAYOUT_REQUEST_DEADLINE_SECONDS,
    LayoutSolverError,
)
from app.domains.rendering.furniture_layout import (
    CATALOG_VERSION,
    LAYOUT_SOLVER_VERSION,
    RULESET_VERSION,
    SCHEMA_VERSION,
    SOLVER_TYPE,
    FurnitureItem,
    LayoutViolation,
    kitchen_hint_from_rooms,
    layout_structure_hash,
    rebuild_fixed_items,
    validate_layout,
)
from app.domains.rendering.structure_validation import structure_snapshot_source
from app.domains.scene_compiler.binding_context import build_binding_resolver_context
from app.domains.scene_compiler.catalog import load_ready_design_assets
from app.domains.scene_compiler.layout_cache import cached_room_layout, layout_dependency_hash
from app.domains.scene_compiler.model_aware_layout import (
    solve_model_aware_room_layout,
)
from app.domains.scene_compiler.schemas import DesignAssetBinding
from app.integrations.kujiale.base import KujialeAdapter
from app.integrations.kujiale.cache import KujialeCache
from app.integrations.kujiale.schemas import (
    KujialeFloorPlan,
    KujialeFloorPlanDetail,
    KujialeStructureMesh,
)


class FloorPlanNotFoundError(Exception):
    pass


class FloorPlanSearchValidationError(Exception):
    """户型搜索参数不足以构造安全查询（缺 keyword/area_id 等）。"""

    pass


class StructureResolutionError(Exception):
    pass


_SNAPSHOT_AREA_QUANTUM = Decimal("0.01")
_PARTIAL_LAYOUT_FAILURE_CODES = frozenset({"LAYOUT_SOLVER_INFEASIBLE"})


def _snapshot_area(value: float) -> Decimal:
    """与 floor_plan_snapshots NUMERIC(10,2) 保持同一精度，避免小数面积重复建版。"""
    return Decimal(str(value)).quantize(_SNAPSHOT_AREA_QUANTUM, rounding=ROUND_HALF_UP)


class LayoutValidationError(Exception):
    """用户布局非法(家具超出房间)。携带结构化违规供前端定位到具体家具。"""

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
        slot_id=view.slot_id,
        name=view.name,
        role=view.role,
        x_mm=view.x_mm,
        y_mm=view.y_mm,
        width_mm=view.width_mm,
        depth_mm=view.depth_mm,
        height_mm=view.height_mm,
        orientation_deg=view.orientation_deg,
        required_category=view.required_category,
        room_type_code=view.room_type_code,
        zone_id=view.zone_id,
        zone_type_code=view.zone_type_code,
        spatial_context_hash=view.spatial_context_hash,
        mounting_mode=view.mounting_mode,
        base_elevation_mm=view.base_elevation_mm,
        support_slot_id=view.support_slot_id,
        placement_profile=view.placement_profile,
        placement_rule_version=view.placement_rule_version,
        group_id=view.group_id,
        parent_slot_id=view.parent_slot_id,
        seat_index=view.seat_index,
        dining_rule_version=view.dining_rule_version,
        sofa_geometry=view.sofa_geometry,
    )


def _item_to_view(item: FurnitureItem) -> FurnitureItemView:
    """保留求解器几何精度，避免序列化取整后把贴墙家具推到房间外。"""

    return FurnitureItemView(
        slot_id=item.slot_id,
        name=item.name,
        role=item.role,
        x_mm=item.x_mm,
        y_mm=item.y_mm,
        width_mm=item.width_mm,
        depth_mm=item.depth_mm,
        height_mm=item.height_mm,
        orientation_deg=item.orientation_deg,
        required_category=item.required_category,
        room_type_code=item.room_type_code,
        zone_id=item.zone_id,
        zone_type_code=item.zone_type_code,
        spatial_context_hash=item.spatial_context_hash,
        mounting_mode=item.mounting_mode,
        base_elevation_mm=item.base_elevation_mm,
        support_slot_id=item.support_slot_id,
        placement_profile=item.placement_profile,
        placement_rule_version=item.placement_rule_version,
        group_id=item.group_id,
        parent_slot_id=item.parent_slot_id,
        seat_index=item.seat_index,
        dining_rule_version=item.dining_rule_version,
        sofa_geometry=item.sofa_geometry,
    )


def _same_layout_pose(left: FurnitureItemView, right: FurnitureItemView) -> bool:
    return (
        math.isclose(left.x_mm, right.x_mm, rel_tol=0, abs_tol=1e-6)
        and math.isclose(left.y_mm, right.y_mm, rel_tol=0, abs_tol=1e-6)
        and abs((left.orientation_deg - right.orientation_deg + 180) % 360 - 180) <= 1e-6
    )


def _expand_dining_overrides(
    current_items: list[FurnitureItemView],
    requested: dict[str, FurnitureItemView],
    violations: list[LayoutViolation],
) -> dict[str, FurnitureItemView]:
    """只从当前布局取组关系；请求只能指定根姿态，不能独立改变餐椅。"""
    expanded = dict(requested)
    groups: dict[str, list[FurnitureItemView]] = {}
    for item in current_items:
        if item.group_id is not None:
            groups.setdefault(item.group_id, []).append(item)
    for members in groups.values():
        if not any(member.slot_id in requested for member in members):
            continue
        roots = [item for item in members if item.parent_slot_id is None]
        if len(roots) != 1:
            violations.append(
                LayoutViolation(
                    members[0].slot_id,
                    "invalid_dining_group",
                    "餐组缺少唯一根成员，请刷新布局",
                )
            )
            continue
        root = roots[0]
        target = requested.get(root.slot_id, root)
        if not all(
            math.isfinite(value)
            for value in (
                target.x_mm,
                target.y_mm,
                target.orientation_deg,
            )
        ):
            violations.append(
                LayoutViolation(
                    root.slot_id,
                    "invalid_dining_pose",
                    "餐组位置和朝向必须为有限数值",
                )
            )
            continue
        delta = math.radians(target.orientation_deg % 360 - root.orientation_deg % 360)
        cosine, sine = math.cos(delta), math.sin(delta)
        for member in members:
            dx, dy = member.x_mm - root.x_mm, member.y_mm - root.y_mm
            pose = member.model_copy(
                update={
                    "x_mm": target.x_mm + dx * cosine - dy * sine,
                    "y_mm": target.y_mm + dx * sine + dy * cosine,
                    "orientation_deg": (member.orientation_deg + math.degrees(delta)) % 360,
                }
            )
            if not all(
                math.isfinite(value)
                for value in (
                    pose.x_mm,
                    pose.y_mm,
                    pose.orientation_deg,
                )
            ):
                violations.append(
                    LayoutViolation(
                        member.slot_id,
                        "invalid_dining_pose",
                        "餐组变换超出有效坐标范围",
                    )
                )
                continue
            explicit = requested.get(member.slot_id)
            # 允许整房原样回传，或回传与根变换完全一致的椅姿态。
            if (
                member is not root
                and explicit is not None
                and not (_same_layout_pose(explicit, member) or _same_layout_pose(explicit, pose))
            ):
                violations.append(
                    LayoutViolation(
                        member.slot_id,
                        "dining_chair_pose_locked",
                        "餐椅不能独立移动或旋转，请移动餐桌",
                    )
                )
            expanded[member.slot_id] = pose
    return expanded


class FloorPlanService:
    def __init__(
        self,
        db_session: Session,
        adapter: KujialeAdapter | None,
        cache: KujialeCache | None,
        storage: Storage | None = None,
        design_model_storage: Storage | None = None,
        storage_url_expire_seconds: int = 600,
    ) -> None:
        self.db_session = db_session
        self.adapter = adapter
        self.cache = cache
        self.storage = storage
        self.design_model_storage = design_model_storage
        self.storage_url_expire_seconds = storage_url_expire_seconds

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
    ) -> FloorPlanSearchResponse:
        search_keyword = (keyword or community or "").strip() or None
        search_area_id = area_id
        scope_community_id: str | None = None

        if community_id and self.cache is not None:
            resolved_keyword, resolved_area_id = self._resolve_community_search_params(
                community_id=community_id,
                community=community,
                keyword=keyword,
                area_id=area_id,
            )
            if resolved_keyword:
                search_keyword = resolved_keyword
            if resolved_area_id is not None:
                search_area_id = resolved_area_id
            # 缓存能解析出 keyword+area 时走平台模式（不传 community_id）；
            # 否则保留 community_id，避免无约束宽搜。
            if search_keyword and search_area_id is not None:
                scope_community_id = None
            else:
                scope_community_id = community_id
        elif community_id:
            # 无 cache 时无法解析小区名/城市：若请求已自带完整 keyword+area，仍可宽搜；
            # 否则保留 community_id 约束。
            if search_keyword and search_area_id is not None:
                scope_community_id = None
            else:
                scope_community_id = community_id

        if not search_keyword and scope_community_id is None:
            raise FloorPlanSearchValidationError(
                "户型搜索需要 keyword（或 community）与 area_id，或可解析的 community_id"
            )
        # 真实酷家乐 API 不接受 city；地理范围只能靠 area_id 或 community_id。
        # 若调用方只传了 city 名，尽量解析为 area_id，避免全国关键词宽搜。
        if search_area_id is None and city:
            search_area_id = self._resolve_area_id_from_city(city)
        if search_keyword and search_area_id is None and scope_community_id is None:
            raise FloorPlanSearchValidationError("按关键词搜索户型时必须提供 area_id（城市区域）")

        page = self.adapter.search_floorplans(
            city=None if search_area_id is not None else city,
            community=community,
            keyword=search_keyword,
            area_id=search_area_id,
            community_id=scope_community_id,
            spec_type=spec_type,
            area_type=area_type,
            start=start,
            num=num,
        )
        if page.items and self.cache is not None:
            self.cache.save_floorplans(page.items)
        return FloorPlanSearchResponse(
            total=page.total,
            start=start,
            num=num,
            items=[self._to_search_result(floorplan) for floorplan in page.items],
        )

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

        # 同一 plan 的快照创建以酷家乐缓存主行串行化。PostgreSQL 的 FOR UPDATE
        # 可避免多个 API worker 同时查无后各插一份；SQLite 测试环境按串行调用验证。
        self.db_session.execute(
            select(db_models.KujialeFloorplan.plan_id)
            .where(db_models.KujialeFloorplan.plan_id == plan_id)
            .with_for_update()
        ).scalar_one_or_none()
        reusable = self._find_matching_snapshots(floorplan, mesh)
        if reusable is not None:
            floorplan_row, structure_row = reusable
            log_event(
                "floorplan.snapshot.reused",
                plan_id=plan_id,
                floor_plan_snapshot_id=floorplan_row.id,
                structure_snapshot_id=structure_row.id,
            )
            response = CreateSnapshotResponse(
                floor_plan_snapshot=self._to_floorplan_snapshot(floorplan_row),
                structure_snapshot=self._to_structure_snapshot(structure_row),
            )
            # 释放 plan 行锁，并持久化本轮结构解析可能补齐的 Kujiale 缓存。
            self.db_session.commit()
            return response

        floorplan_row = db_models.FloorPlanSnapshot(
            id=str(uuid4()),
            source_plan_id=floorplan.plan_id,
            city=floorplan.city,
            community_name=floorplan.community_name,
            name=floorplan.name,
            area_square_meters=_snapshot_area(floorplan.area_square_meters),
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

    def _find_matching_snapshots(
        self,
        floorplan: KujialeFloorPlanDetail,
        mesh: KujialeStructureMesh,
    ) -> tuple[db_models.FloorPlanSnapshot, db_models.StructureSnapshot] | None:
        """只复用最新且内容完全一致的不可变快照；上游结构变化时保留新版本。"""
        structure_row = self.db_session.scalar(
            select(db_models.StructureSnapshot)
            .join(db_models.StructureSnapshot.floor_plan_snapshot)
            .where(db_models.FloorPlanSnapshot.source_plan_id == floorplan.plan_id)
            .where(
                db_models.StructureSnapshot.source_structure_snapshot_id.is_(None),
                db_models.StructureSnapshot.created_by_user_id.is_(None),
            )
            .options(selectinload(db_models.StructureSnapshot.floor_plan_snapshot))
            .order_by(
                db_models.StructureSnapshot.created_at.desc(),
                db_models.StructureSnapshot.id.desc(),
            )
            .limit(1)
        )
        if structure_row is None:
            return None
        floorplan_row = structure_row.floor_plan_snapshot
        # 存储从未启用→已启用时创建带原始对象 URL 的新版本，不复用缺留档的旧行。
        if self.storage is not None and (
            not floorplan_row.raw_snapshot_url or not structure_row.raw_snapshot_url
        ):
            return None
        expected_area = _snapshot_area(floorplan.area_square_meters)
        if (
            floorplan_row.city != floorplan.city
            or floorplan_row.community_name != floorplan.community_name
            or floorplan_row.name != floorplan.name
            or floorplan_row.area_square_meters != expected_area
            or floorplan_row.room_summary != floorplan.room_summary
            or structure_row.rooms != mesh.roomInfoList
            or structure_row.walls != mesh.wallProfile
            or structure_row.openings != mesh.holeInfoList
            or structure_row.element_mesh_summary != mesh.elementMeshInfoList
        ):
            return None
        return floorplan_row, structure_row

    def list_areas(self) -> FloorPlanAreaCatalog:
        return self.adapter.list_areas()

    def _resolve_area_id_from_city(self, city: str) -> int | None:
        """将城市名解析为唯一 area_id；无法唯一匹配时返回 None。"""
        query = city.strip()
        if not query:
            return None
        query_norm = query.rstrip("市")
        matches: list[int] = []
        for province in self.adapter.list_areas().provinces:
            for city_row in province.cities:
                name = city_row.name.strip()
                if name == query or name.rstrip("市") == query_norm:
                    matches.append(city_row.id)
        if len(matches) == 1:
            return matches[0]
        return None

    def _resolve_community_search_params(
        self,
        *,
        community_id: str,
        community: str | None,
        keyword: str | None,
        area_id: int | None,
    ) -> tuple[str | None, int | None]:
        resolved_keyword = (keyword or community or "").strip() or None
        resolved_area_id = area_id
        if self.cache is None:
            return resolved_keyword, resolved_area_id

        community_meta = self.cache.get_community_by_id(community_id)
        if community_meta is None:
            return resolved_keyword, resolved_area_id

        if not resolved_keyword:
            resolved_keyword = community_meta.name
        if resolved_area_id is None:
            resolved_area_id = community_meta.city_id
        return resolved_keyword, resolved_area_id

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
        # #12(OPT3-5):先查本地缓存(已存搜索结果),命中免重复打 Kujiale API
        cached = self.cache.get_floorplan_by_plan_id(plan_id)
        # create_design/save_design_id 可能先写入只有 plan_id 的占位缓存行；名称、城市、
        # 面积等不完整时不得拿来固化快照，否则第二次进入会生成退化元数据的新版本。
        if (
            cached is not None
            and cached.name.strip()
            and cached.city.strip()
            and cached.community_name.strip()
            and cached.area_square_meters > 0
        ):
            return cached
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

    def _get_accessible_structure_snapshot(
        self,
        snapshot_id: str,
        user_id: str | None,
    ) -> db_models.StructureSnapshot:
        row = self.db_session.get(db_models.StructureSnapshot, snapshot_id)
        if row is None or (
            row.created_by_user_id is not None and row.created_by_user_id != user_id
        ):
            raise FloorPlanNotFoundError(snapshot_id)
        return row

    def get_structure_snapshot(
        self,
        snapshot_id: str,
        user_id: str | None = None,
    ) -> StructureSnapshot:
        """按 id 读取结构快照本体(供效果页 3D 预览复用 layout-confirm 同一份几何)。"""
        row = self._get_accessible_structure_snapshot(snapshot_id, user_id)
        return self._to_structure_snapshot(row)

    def get_wall_edit_capabilities(
        self,
        snapshot_id: str,
        *,
        user_id: str,
    ) -> WallEditCapabilitiesResponse:
        row = self._get_accessible_structure_snapshot(snapshot_id, user_id)
        capabilities = build_wall_edit_capabilities(self._structure_payload(row))
        return WallEditCapabilitiesResponse(
            structure_snapshot_id=row.id,
            walls=[
                WallEditCapability(
                    wall_id=capability.wall_id,
                    editable=capability.editable,
                    allowed_operations=capability.allowed_operations,
                    blocked_reason=capability.blocked_reason,
                    adjacent_room_ids=capability.adjacent_room_ids,
                )
                for capability in capabilities
            ],
        )

    def apply_wall_edits(
        self,
        snapshot_id: str,
        *,
        user_id: str,
        idempotency_key: str,
        operations: list[dict],
    ) -> ApplyWallEditsResponse:
        normalized_key = idempotency_key.strip()
        if not normalized_key or len(normalized_key) > 128:
            raise WallEditValidationError("IDEMPOTENCY_KEY_INVALID")
        normalized_operations = deepcopy(operations)
        existing = self._find_wall_edit_by_idempotency(user_id, normalized_key)
        if existing is not None:
            return self._replay_wall_edit(
                existing,
                source_snapshot_id=snapshot_id,
                operations=normalized_operations,
            )

        source = self._get_accessible_structure_snapshot(snapshot_id, user_id)
        result = apply_wall_edit_operations(
            self._structure_payload(source),
            normalized_operations,
        )
        payload = result.structure_snapshot
        derived = db_models.StructureSnapshot(
            id=str(uuid4()),
            floor_plan_snapshot_id=source.floor_plan_snapshot_id,
            rooms=payload["rooms"],
            walls=payload["walls"],
            openings=payload["openings"],
            element_mesh_summary=payload["element_mesh_summary"],
            raw_snapshot_url=None,
            source_structure_snapshot_id=source.id,
            created_by_user_id=user_id,
            edit_revision=source.edit_revision + 1,
            edit_request_id=normalized_key,
            edit_operations=normalized_operations,
        )
        self.db_session.add(derived)
        try:
            self.db_session.commit()
        except IntegrityError:
            self.db_session.rollback()
            concurrent = self._find_wall_edit_by_idempotency(user_id, normalized_key)
            if concurrent is None:
                raise
            return self._replay_wall_edit(
                concurrent,
                source_snapshot_id=snapshot_id,
                operations=normalized_operations,
            )
        self.db_session.refresh(derived)
        log_event(
            "floorplan.wall_edit.applied",
            user_id=user_id,
            source_structure_snapshot_id=source.id,
            structure_snapshot_id=derived.id,
            edit_revision=derived.edit_revision,
            operation_types=[operation.get("type") for operation in normalized_operations],
        )
        return self._wall_edit_response(source.id, derived, result)

    def _find_wall_edit_by_idempotency(
        self,
        user_id: str,
        idempotency_key: str,
    ) -> db_models.StructureSnapshot | None:
        return self.db_session.scalar(
            select(db_models.StructureSnapshot).where(
                db_models.StructureSnapshot.created_by_user_id == user_id,
                db_models.StructureSnapshot.edit_request_id == idempotency_key,
            )
        )

    def _replay_wall_edit(
        self,
        existing: db_models.StructureSnapshot,
        *,
        source_snapshot_id: str,
        operations: list[dict],
    ) -> ApplyWallEditsResponse:
        if (
            existing.source_structure_snapshot_id != source_snapshot_id
            or existing.edit_operations != operations
        ):
            raise WallEditConflictError("IDEMPOTENCY_PAYLOAD_CONFLICT")
        source = self._get_accessible_structure_snapshot(
            existing.source_structure_snapshot_id,
            existing.created_by_user_id,
        )
        result = apply_wall_edit_operations(self._structure_payload(source), operations)
        return self._wall_edit_response(source.id, existing, result)

    def _wall_edit_response(
        self,
        source_snapshot_id: str,
        derived: db_models.StructureSnapshot,
        result,
    ) -> ApplyWallEditsResponse:
        return ApplyWallEditsResponse(
            source_structure_snapshot_id=source_snapshot_id,
            structure_snapshot=self._to_structure_snapshot(derived),
            edit_revision=derived.edit_revision,
            changed_room_ids=result.changed_room_ids,
            removed_room_ids=result.removed_room_ids,
            removed_opening_ids=result.removed_opening_ids,
            warnings=result.warnings,
        )

    @staticmethod
    def _structure_payload(structure: db_models.StructureSnapshot) -> dict:
        return {
            "id": structure.id,
            "floor_plan_snapshot_id": structure.floor_plan_snapshot_id,
            "rooms": deepcopy(structure.rooms or []),
            "walls": deepcopy(structure.walls or []),
            "openings": deepcopy(structure.openings or []),
            "element_mesh_summary": deepcopy(structure.element_mesh_summary or []),
            "raw_snapshot_url": structure.raw_snapshot_url,
        }

    def get_structure_layout_version(
        self, snapshot_id: str, user_id: str | None = None,
        tenant_id: str = DEFAULT_TENANT_ID,
    ) -> StructureLayoutVersion:
        row = self._get_accessible_structure_snapshot(snapshot_id, user_id)
        source = structure_snapshot_source(row)
        structure_hash = layout_structure_hash(source)
        override = self._load_override(snapshot_id, user_id, tenant_id)
        stale = bool(override and (override.structure_hash != structure_hash
                     or override.solver_version != LAYOUT_SOLVER_VERSION))
        stale = stale or (override is None and self._has_ancestor_layout_override(
            row, user_id, tenant_id,
        ))
        assets = load_ready_design_assets(self.db_session, tenant_id=tenant_id)
        context = build_binding_resolver_context(
            self.db_session, tenant_id=tenant_id, style_template_id=None,
        )
        return StructureLayoutVersion(
            structure_snapshot_id=snapshot_id, structure_hash=structure_hash,
            edit_revision=row.edit_revision, override_stale=stale,
            layout_revision=override.layout_revision if override and not stale else 0,
            dependency_hash=layout_dependency_hash(
                snapshot=row, source=source, user_id=user_id,
                tenant_id=tenant_id, ready_assets=assets, context=context, override=override,
            ),
        )

    def get_structure_layout(
        self,
        snapshot_id: str,
        user_id: str | None = None,
        tenant_id: str = DEFAULT_TENANT_ID,
        *,
        allow_partial: bool = False,
        deadline_monotonic: float | None = None,
        _resolved_bindings: dict[str, DesignAssetBinding] | None = None,
        _cache_in_transaction: bool = False,
    ) -> StructureLayoutResponse:
        """LI-1/LI-2 布局读取:结构快照 → 求解器几何布局,叠加用户覆盖(钉住重排)。

        资源身份用结构快照。无覆盖时求解器确定性(同快照恒同布局);有覆盖且结构指纹
        匹配则用户钉住件不动、其余绕开重排;快照结构变更致覆盖失效则回退求解器布局并
        标记 override_stale(不静默套用旧摆位)。只有 allow_partial=True 时才隔离
        单房间已证明无解；默认与布局保存均保持整户失败语义。
        """
        request_deadline = (
            deadline_monotonic
            if deadline_monotonic is not None
            else time.monotonic() + LAYOUT_REQUEST_DEADLINE_SECONDS
        )
        row = self._get_accessible_structure_snapshot(snapshot_id, user_id)
        source = structure_snapshot_source(row)
        model = SpatialModelBuilder().build(source)
        structure_hash = layout_structure_hash(source)

        override = self._load_override(snapshot_id, user_id, tenant_id)
        override_stale = bool(
            override is not None
            and (
                override.structure_hash != structure_hash
                or override.solver_version != LAYOUT_SOLVER_VERSION
            )
        ) or (override is None and self._has_ancestor_layout_override(row, user_id, tenant_id))
        revision = 0
        fixed_by_room: dict[str, list[FurnitureItem]] = {}
        if override is not None:
            if (
                override.structure_hash == structure_hash
                and override.solver_version == LAYOUT_SOLVER_VERSION
            ):
                revision = override.layout_revision
                fixed_by_room = rebuild_fixed_items(override.overrides)

        # 资产元数据决定布局几何，与是否配置 URL 签名存储无关；存储仅影响绑定出参。
        ready_assets = load_ready_design_assets(
            self.db_session,
            tenant_id=tenant_id,
        )
        binding_context = build_binding_resolver_context(
            self.db_session,
            tenant_id=tenant_id,
            style_template_id=None,
        )

        dependency_hash = layout_dependency_hash(
            snapshot=row, source=source, user_id=user_id, tenant_id=tenant_id,
            ready_assets=ready_assets, context=binding_context, override=override,
        )
        rooms: list[RoomLayoutView] = []
        failed_rooms: list[RoomLayoutFailureView] = []
        failed_room_errors: list[LayoutSolverError] = []
        selected_bindings: dict[str, DesignAssetBinding] = {}
        kitchen_hint = kitchen_hint_from_rooms(model.rooms)  # 客餐一体空间的餐区靠厨房
        for room in model.rooms:
            if len(room.polygon) < 3:
                continue
            room_label = room.name or room.room_type
            try:
                result = cached_room_layout(
                    self.db_session, tenant_id=tenant_id, user_id=user_id,
                    snapshot_id=snapshot_id, solve=solve_model_aware_room_layout,
                    room=room, structure_hash=structure_hash,
                    # 保存时缓存与覆盖一起提交/回滚，避免保存成功后预览又求解一次。
                    _cache_session=self.db_session if _cache_in_transaction else None,
                    room_label=room_label,
                    ready_assets=ready_assets,
                    context=binding_context,
                    layout_revision=revision,
                    openings=model.openings,
                    walls=model.walls,
                    structural_elements=model.structural_elements,
                    fixed_items=fixed_by_room.get(room.id),
                    kitchen_hint=kitchen_hint,
                    deadline_monotonic=request_deadline,
                )
            except LayoutSolverError as error:
                # 超时通常意味着整次请求的共享预算已不足，继续求解其它房间只会
                # 制造更多超时；模型无效/终态校验失败也不得降级为部分成功。
                # 只在调用方显式 opt-in 后隔离已证明无解的当前房间。
                if (
                    not allow_partial
                    or error.retryable
                    or error.code not in _PARTIAL_LAYOUT_FAILURE_CODES
                ):
                    raise
                failed_room_errors.append(error)
                failed_rooms.append(
                    RoomLayoutFailureView(
                        room_id=error.room_id or room.id,
                        room_label=room_label,
                        code=error.code,
                        message=str(error),
                        retryable=False,
                    )
                )
                log_event(
                    "floorplan.layout.room_skipped",
                    snapshot_id=snapshot_id,
                    room_id=error.room_id or room.id,
                    room_label=room_label,
                    failure_code=error.code,
                )
                continue
            layout = result.layout
            selected_bindings.update(result.bindings_by_slot)
            rooms.append(
                RoomLayoutView(
                    room_id=room.id,
                    room_label=room_label,
                    origin_world_x=layout.origin_world_x,
                    origin_world_y=layout.origin_world_y,
                    polygon=[
                        [p.x - layout.origin_world_x, p.y - layout.origin_world_y]
                        for p in room.polygon
                    ],
                    # FurnitureItem.to_dict() 为稳定内容哈希保留 0.1 精度，不适合
                    # 可回写的布局 API；斜墙上的角度/中心点一旦取整会产生亚毫米越界。
                    items=[_item_to_view(item) for item in layout.items],
                    skipped=layout.skipped,
                    skipped_details=[
                        LayoutSkippedItemView(
                            slot_id=slot_id,
                            name=name,
                            reason=reason,
                        )
                        for name, (slot_id, reason) in zip(
                            layout.skipped,
                            layout.skipped_reasons.items(),
                            strict=True,
                        )
                    ],
                    actual_coverage=layout.actual_coverage,
                    target_coverage=layout.target_coverage,
                    quality_warnings=layout.quality_warnings,
                )
            )

        # 如果所有有效空间都无解，仍按原错误契约返回 422；部分成功才返回 200。
        if not rooms and failed_room_errors:
            raise failed_room_errors[0]

        asset_bindings = self._resolve_layout_asset_bindings(
            rooms,
            selected_bindings=selected_bindings,
        )
        # 内部保存路径消费本次求解的权威身份，不依赖 API 的签名/展示投影。
        # 使用调用方局部容器，避免服务实例缓存串用不同请求的绑定。
        if _resolved_bindings is not None:
            _resolved_bindings.update(selected_bindings)
        return StructureLayoutResponse(
            structure_snapshot_id=snapshot_id,
            structure_hash=structure_hash,
            schema_version=SCHEMA_VERSION,
            solver_type=SOLVER_TYPE,
            catalog_version=CATALOG_VERSION,
            ruleset_version=RULESET_VERSION,
            rooms=rooms,
            failed_rooms=failed_rooms,
            layout_revision=revision,
            override_stale=override_stale,
            dependency_hash=dependency_hash,
            asset_bindings=asset_bindings,
        )

    def _resolve_layout_asset_bindings(
        self,
        rooms: list[RoomLayoutView],
        *,
        selected_bindings: dict[str, DesignAssetBinding],
    ) -> list[LayoutAssetBinding]:
        """下发求解时已钉定的资产；无模型存储时跳过 URL 签名。

        layout 时点没有 style_kit；最终渲染会用实际风格再次执行同一模型感知求解。
        """
        if self.design_model_storage is None:
            return []
        bindings: list[LayoutAssetBinding] = []
        for room in rooms:
            for item in room.items:
                binding = selected_bindings[item.slot_id]
                bindings.append(
                    LayoutAssetBinding(
                        slot_id=binding.slot_id,
                        status=binding.status,
                        reason_code=binding.reason_code,
                        design_asset_id=binding.design_asset_id,
                        content_version=binding.content_version,
                        plan_2d=self._layout_lod(binding.plan_2d),
                        preview_lod2=self._layout_lod(binding.preview_lod2),
                        derivation_job_id=binding.derivation_job_id,
                    )
                )
        return bindings

    def _layout_lod(self, lod) -> LayoutAssetLod | None:  # noqa: ANN001
        if lod is None:
            return None
        return LayoutAssetLod(
            purpose=lod.purpose,
            uri=self._sign_layout_uri(lod.uri),
            content_hash=lod.content_hash,
            content_version=lod.content_version,
            format=lod.format,
            byte_size=lod.byte_size,
        )

    def _sign_layout_uri(self, uri: str) -> str:
        # 出参边界把 storage:// 句柄换成限时签名 URL;非 storage 句柄原样返回
        if uri.startswith("storage://") and self.design_model_storage is not None:
            return self.design_model_storage.signed_url(
                uri[len("storage://") :],
                expires_seconds=self.storage_url_expire_seconds,
            )
        return uri

    def save_layout_override(
        self,
        snapshot_id: str,
        user_id: str,
        request: SaveLayoutOverrideRequest,
        tenant_id: str = DEFAULT_TENANT_ID,
    ) -> StructureLayoutResponse:
        """LI-2 保存用户布局覆盖:与当前整房布局合并后校验并持久化。

        请求中的 items 是本次显式修改项；同房间其它家具保持当前坐标与尺寸，避免
        拖动沙发时依赖它生成的座椅、茶几等被再次求解而发生联动。
        """
        row = self._get_accessible_structure_snapshot(snapshot_id, user_id)
        source = structure_snapshot_source(row)
        model = SpatialModelBuilder().build(source)
        structure_hash = layout_structure_hash(source)
        rooms_by_id = {r.id: r for r in model.rooms}

        request_deadline = time.monotonic() + LAYOUT_REQUEST_DEADLINE_SECONDS
        existing = self._load_override(snapshot_id, user_id, tenant_id)
        existing_stale = existing is not None and (
            existing.structure_hash != structure_hash
            or existing.solver_version != LAYOUT_SOLVER_VERSION
        )
        actual_revision = 0 if existing is None or existing_stale else existing.layout_revision
        if request.expected_revision != actual_revision:
            raise LayoutRevisionConflictError(
                request.expected_revision,
                actual_revision,
            )

        resolved_bindings: dict[str, DesignAssetBinding] = {}
        current_layout = self.get_structure_layout(
            snapshot_id,
            user_id=user_id,
            tenant_id=tenant_id,
            allow_partial=False,
            deadline_monotonic=request_deadline,
            _resolved_bindings=resolved_bindings,
        )
        current_items_by_room = {room.room_id: room.items for room in current_layout.rooms}
        # revision=0 也可能来自规则切换后的旧覆盖，不能据此接受旧页面意图。
        grouped_items = [
            item
            for room in current_layout.rooms
            for item in room.items
            if item.group_id is not None
        ]
        if grouped_items and (
            getattr(request, "expected_ruleset_version", None) != current_layout.ruleset_version
            or getattr(request, "expected_structure_hash", None) != current_layout.structure_hash
        ):
            raise LayoutValidationError(
                [
                    LayoutViolation(
                        grouped_items[0].slot_id,
                        "layout_context_stale",
                        "餐组布局规则或结构已变化，请刷新并重新确认布局",
                    )
                ]
            )
        violations: list[LayoutViolation] = []
        overrides_payload: dict[str, list[dict]] = (
            deepcopy(existing.overrides or {})
            if existing is not None and not existing_stale
            else {}
        )
        for room_ov in request.rooms:
            room = rooms_by_id.get(room_ov.room_id)
            if room is None or len(room.polygon) < 3:
                continue  # 忽略未知/退化房
            requested_by_slot: dict[str, FurnitureItemView] = {}
            for requested_item in room_ov.items:
                if requested_item.slot_id in requested_by_slot:
                    violations.append(
                        LayoutViolation(
                            slot_id=requested_item.slot_id,
                            kind="duplicate_slot",
                            message="同一家具位置不能重复提交",
                        )
                    )
                    continue
                requested_by_slot[requested_item.slot_id] = requested_item

            current_items = current_items_by_room.get(room_ov.room_id, [])
            known_slot_ids = {item.slot_id for item in current_items}
            for unknown_slot_id in sorted(requested_by_slot.keys() - known_slot_ids):
                violations.append(
                    LayoutViolation(
                        slot_id=unknown_slot_id,
                        kind="unknown_slot",
                        message="家具位不属于当前房间或已过期，请刷新后重试",
                    )
                )

            requested_by_slot = _expand_dining_overrides(
                current_items,
                requested_by_slot,
                violations,
            )
            merged_views: list[FurnitureItemView] = []
            for current_item in current_items:
                requested_item = requested_by_slot.get(current_item.slot_id)
                if requested_item is None:
                    merged_views.append(current_item)
                    continue
                # 覆盖接口只接受用户的摆位意图。家具身份和尺寸由当前
                # 目录/模型绑定决定，不信任客户端回传值。
                merged_views.append(
                    current_item.model_copy(
                        update={
                            "x_mm": requested_item.x_mm,
                            "y_mm": requested_item.y_mm,
                            "orientation_deg": requested_item.orientation_deg,
                        }
                    )
                )
            items = [_view_to_item(item) for item in merged_views]
            violations.extend(
                validate_layout(
                    items,
                    room,
                    walls=model.walls,
                    structural_elements=model.structural_elements,
                    check_furniture_conflicts=True,
                    openings=model.openings,
                    deferred_dining_pairs=frozenset(
                        frozenset((table.slot_id, chair.slot_id))
                        for table in current_items
                        for chair in current_items
                        if table.required_category == "dining_table"
                        and chair.required_category == "dining_chair"
                        and table.group_id is not None
                        and table.group_id == chair.group_id
                        and chair.parent_slot_id == table.slot_id
                        and chair.seat_index is not None
                        and table.dining_rule_version == "dining-group-v1"
                        and chair.dining_rule_version == "dining-group-v1"
                    ),
                )
            )
            overrides_payload[room_ov.room_id] = [item.model_dump() for item in merged_views]
            # 保存固定服务端实际资产与版本，不能因目录新增候选而静默换模。
            # 资产身份只写内部覆盖 JSON，不从客户端回传字段读取。
            bound_ids = {
                binding.slot_id: binding
                for binding in resolved_bindings.values()
                if binding.status == "resolved"
            }
            for member in overrides_payload[room_ov.room_id]:
                if member["slot_id"] in bound_ids:
                    binding = bound_ids[member["slot_id"]]
                    member["asset_id"] = binding.design_asset_id
                    member["asset_content_version"] = binding.content_version
        if violations:
            raise LayoutValidationError(violations)

        if existing is None:
            self.db_session.add(
                db_models.FurnitureLayoutOverride(
                    id=str(uuid4()),
                    tenant_id=tenant_id,
                    user_id=user_id,
                    structure_snapshot_id=snapshot_id,
                    structure_hash=structure_hash,
                    solver_version=LAYOUT_SOLVER_VERSION,
                    layout_revision=1,
                    overrides=overrides_payload,
                )
            )
        else:
            # 检查与写入必须原子执行，不能让两个同版本请求都通过后覆盖彼此。
            changed = self.db_session.execute(
                update(db_models.FurnitureLayoutOverride)
                .where(
                    db_models.FurnitureLayoutOverride.id == existing.id,
                    db_models.FurnitureLayoutOverride.layout_revision == existing.layout_revision,
                    db_models.FurnitureLayoutOverride.structure_hash == existing.structure_hash,
                    db_models.FurnitureLayoutOverride.solver_version == existing.solver_version,
                    db_models.FurnitureLayoutOverride.updated_at == existing.updated_at,
                )
                .values(
                    overrides=overrides_payload,
                    structure_hash=structure_hash,
                    solver_version=LAYOUT_SOLVER_VERSION,
                    layout_revision=actual_revision + 1,
                )
                .execution_options(synchronize_session=False)
            )
            if changed.rowcount != 1:
                self.db_session.rollback()
                latest = self._load_override(snapshot_id, user_id, tenant_id)
                raise LayoutRevisionConflictError(
                    request.expected_revision, latest.layout_revision if latest else 0,
                )
            self.db_session.expire(existing)
        # 求解器失败时不能把“保存成功但响应失败”的半完成状态留在数据库。
        # 先 flush 让同一会话读取到覆盖，再生成完整布局；仅在求解成功后提交。
        try:
            self.db_session.flush()
        except IntegrityError:
            self.db_session.rollback()
            latest = self._load_override(snapshot_id, user_id, tenant_id)
            if existing is None and latest is not None:
                raise LayoutRevisionConflictError(
                    request.expected_revision, latest.layout_revision,
                ) from None
            raise
        try:
            response = self.get_structure_layout(
                snapshot_id,
                user_id=user_id,
                tenant_id=tenant_id,
                allow_partial=False,
                deadline_monotonic=request_deadline,
                _cache_in_transaction=True,
            )
        except Exception:
            self.db_session.rollback()
            raise
        self.db_session.commit()
        log_event(
            "floorplan.layout_override.saved",
            snapshot_id=snapshot_id,
            user_id=user_id,
            rooms=len(overrides_payload),
        )
        return response

    def _load_override(
        self, snapshot_id: str, user_id: str | None, tenant_id: str
    ) -> db_models.FurnitureLayoutOverride | None:
        if not user_id:
            return None
        return (
            self.db_session.query(db_models.FurnitureLayoutOverride)
            .filter_by(
                tenant_id=tenant_id,
                user_id=user_id,
                structure_snapshot_id=snapshot_id,
            )
            .one_or_none()
        )

    def _has_ancestor_layout_override(
        self,
        structure: db_models.StructureSnapshot,
        user_id: str | None,
        tenant_id: str,
    ) -> bool:
        """派生结构不继承旧摆位，只标记旧覆盖已因结构身份变化而失效。"""
        if not user_id:
            return False
        source_id = structure.source_structure_snapshot_id
        visited: set[str] = set()
        while source_id and source_id not in visited:
            visited.add(source_id)
            if self._load_override(source_id, user_id, tenant_id) is not None:
                return True
            source = self.db_session.get(db_models.StructureSnapshot, source_id)
            source_id = source.source_structure_snapshot_id if source is not None else None
        return False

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
            source_structure_snapshot_id=structure.source_structure_snapshot_id,
            created_by_user_id=structure.created_by_user_id,
            edit_revision=structure.edit_revision,
            edit_request_id=structure.edit_request_id,
            edit_operations=structure.edit_operations,
        )
