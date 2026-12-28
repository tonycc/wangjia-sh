import hashlib
import math
from decimal import ROUND_HALF_UP, Decimal
from uuid import uuid4

from sqlalchemy import select, text
from sqlalchemy.orm import Session, selectinload

from app.core.logging import log_event
from app.core.storage import Storage
from app.db import models as db_models
from app.domains.floorplans.schemas import (
    CreateSnapshotRequest,
    CreateSnapshotResponse,
    FloorPlanAreaCatalog,
    FloorPlanCommunitySearchResult,
    FloorPlanSearchResponse,
    FloorPlanSearchResult,
    FloorPlanSnapshot,
    StructureSnapshot,
)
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


def _snapshot_area(value: float) -> Decimal:
    """与 floor_plan_snapshots NUMERIC(10,2) 保持同一精度，避免小数面积重复建版。"""
    return Decimal(str(value)).quantize(_SNAPSHOT_AREA_QUANTUM, rounding=ROUND_HALF_UP)


class FloorPlanService:
    def __init__(
        self,
        db_session: Session,
        adapter: KujialeAdapter | None,
        cache: KujialeCache | None,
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
        # 在任何供应商调用或缓存写入前锁定逻辑户型，首次创建也不依赖主行已存在。
        # 不锁户型缓存行：写对象存储期间，搜索仍要能更新同一户型。
        if self.db_session.get_bind().dialect.name == "postgresql":
            key = int.from_bytes(hashlib.blake2b(
                ("kujiale-snapshot:" + plan_id).encode(), digest_size=8,
            ).digest(), "big", signed=True)
            self.db_session.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": key})
        floorplan = self._resolve_floorplan(plan_id, plan_metadata)
        mesh = self._resolve_structure(plan_id)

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
            # 释放户型锁，并持久化本轮结构解析可能补齐的 Kujiale 缓存。
            self.db_session.commit()
            return response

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
        if (
            not self.describes_snapshot(floorplan, floorplan_row)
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
        cached = self.cached_communities(area_id=area_id, keyword=keyword)
        if cached:
            return cached
        results = self.adapter.search_communities(area_id=area_id, keyword=keyword)
        if results:
            self.cache.save_communities(results)
            self.cache.save_community_search(
                results, source=self._community_source, area_id=area_id, keyword=keyword
            )
        return results

    def cached_communities(
        self, *, area_id: int, keyword: str
    ) -> list[FloorPlanCommunitySearchResult] | None:
        return self.cache.get_communities(
            source=self._community_source, area_id=area_id, keyword=keyword
        )

    @property
    def _community_source(self) -> str:
        # 管理端可随时切换 mock/real，按适配器区分，避免互相命中。
        return type(self.adapter).__name__

    def searched_floorplan(self, plan_id: str) -> KujialeFloorPlanDetail | None:
        """搜索时存下的完整户型摘要。"""
        cached = self.cache.get_floorplan_by_plan_id(plan_id)
        return cached if cached is not None and self._is_complete(cached) else None

    @staticmethod
    def describes_snapshot(
        floorplan: KujialeFloorPlanDetail, row: db_models.FloorPlanSnapshot
    ) -> bool:
        """快照的摘要与搜索结果是否一致。"""
        return (
            row.city == floorplan.city
            and row.community_name == floorplan.community_name
            and row.name == floorplan.name
            and row.area_square_meters == _snapshot_area(floorplan.area_square_meters)
            and row.room_summary == floorplan.room_summary
        )

    def has_local_structure(self, plan_id: str) -> bool:
        """本地已有有效结构时，建快照不再请求酷家乐。"""
        cached = self.cache.get_structure(plan_id)
        return cached is not None and self._usable_structure(cached)

    def is_usable_snapshot(self, row: db_models.StructureSnapshot) -> bool:
        return self._usable_structure(
            KujialeStructureMesh(
                plan_id="",
                roomInfoList=row.rooms or [],
                wallProfile=row.walls or [],
                holeInfoList=row.openings or [],
                elementMeshInfoList=row.element_mesh_summary or [],
            )
        )

    @staticmethod
    def _is_complete(floorplan: KujialeFloorPlanDetail) -> bool:
        # create_design/save_design_id 可能先写入只有 plan_id 的占位缓存行；名称、城市、
        # 面积等不完整时不得拿来固化快照，否则第二次进入会生成退化元数据的新版本。
        return bool(
            floorplan.name.strip()
            and floorplan.city.strip()
            and math.isfinite(floorplan.area_square_meters)
            and floorplan.area_square_meters > 0
        )

    def _resolve_floorplan(
        self, plan_id: str, plan_metadata: CreateSnapshotRequest | None
    ) -> KujialeFloorPlanDetail:
        # #12(OPT3-5):先查本地缓存(已存搜索结果),命中免重复打 Kujiale API
        cached = self.cache.get_floorplan_by_plan_id(plan_id)
        if cached is not None and self._is_complete(cached):
            return cached
        try:
            detail = self.adapter.get_floorplan(plan_id)
        except Exception as error:
            log_event("floorplan.metadata.lookup_failed", plan_id=plan_id,
                      error_type=type(error).__name__)
            detail = cached
        # 补充调用方已选中的摘要，但空值不能覆盖已有有效信息。
        values = detail.model_dump() if detail else {"plan_id": plan_id}
        if plan_metadata is not None:
            for key, value in plan_metadata.model_dump().items():
                if value and not values.get(key):
                    values[key] = value
        if not detail and plan_metadata is None:
            raise FloorPlanNotFoundError(plan_id)
        if (not all(str(values.get(key) or "").strip() for key in ("city", "name"))
                or not math.isfinite(values.get("area_square_meters", 0))
                or values.get("area_square_meters", 0) <= 0):
            raise StructureResolutionError("户型摘要不完整，请返回搜索页重新选择户型")
        values.setdefault("community_name", "")
        values.setdefault("room_summary", "")
        return KujialeFloorPlanDetail(**values)

    @staticmethod
    def _usable_structure(mesh: KujialeStructureMesh) -> bool:
        # 只检查来源几何，不补造房间；更严格的拓扑验证仍由客户端导入承担。
        from shapely.geometry import Polygon

        from app.domains.floorplans.spatial_model import SpatialModelBuilder

        if not mesh.roomInfoList or not mesh.wallProfile:
            return False
        try:
            builder = SpatialModelBuilder()
            source = mesh.model_dump()
            rooms = builder._mock_rooms_from_room_contours(source)
            if len(rooms) != len(mesh.roomInfoList):
                return False
            for room in rooms:
                points = [(p.x, p.y) for p in room.polygon]
                if not all(math.isfinite(v) for p in points for v in p):
                    return False
                shape = Polygon(points)
                if not shape.is_valid or shape.area <= 1:
                    return False
            model = builder.build(source)
            return bool(model.walls) and all(
                len(w.points) >= 2
                and all(math.isfinite(v) for p in w.points for v in (p.x, p.y))
                and (w.thickness is None or math.isfinite(w.thickness) and w.thickness > 0)
                and all(v is None or math.isfinite(v) for v in (w.bottom_mm, w.top_mm))
                and (w.bottom_mm is None or w.top_mm is None or w.top_mm > w.bottom_mm)
                and any(a != b for a, b in zip(w.points, w.points[1:], strict=False))
                for w in model.walls
            ) and len(model.walls) == len(mesh.wallProfile)
        except (TypeError, ValueError, KeyError, OverflowError):
            return False

    def _resolve_structure(self, plan_id: str) -> KujialeStructureMesh:
        cached = self.cache.get_structure(plan_id)
        if cached is not None and self._usable_structure(cached):
            return cached
        # 本地结构缺失或无效时才重拉；已有方案失败不自动另建方案或覆盖有效缓存。
        design_id = self.cache.get_design_id(plan_id)
        try:
            if not design_id:
                design_id = self.adapter.create_design(plan_id)
                if self.db_session.get_bind().dialect.name == "postgresql":
                    # 外部创建不可回滚；独立提交映射，后续拉取失败也不重复创建供应商方案。
                    with Session(self.db_session.get_bind()) as mapping_session:
                        KujialeCache(mapping_session).save_design_id(plan_id, design_id)
                        mapping_session.commit()
                else:
                    self.cache.save_design_id(plan_id, design_id)
            mesh = self.adapter.get_structure_mesh(design_id)
            if not self._usable_structure(mesh):
                raise ValueError("empty_or_invalid_structure")
            return self.cache.save_structure(plan_id, mesh)
        except Exception as error:
            log_event("floorplan.resolve_structure.failed", plan_id=plan_id,
                      error_type=type(error).__name__)
            raise StructureResolutionError("无法获取有效户型结构，请稍后重试") from error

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

    def _get_public_structure_snapshot(
        self,
        snapshot_id: str,
    ) -> db_models.StructureSnapshot:
        # M3 后仅保留共享的供应商结构；私有编辑正文由 PlanDocument 校验归属。
        row = self.db_session.get(db_models.StructureSnapshot, snapshot_id)
        if row is None:
            raise FloorPlanNotFoundError(snapshot_id)
        return row

    def get_structure_snapshot(
        self,
        snapshot_id: str,
        user_id: str | None = None,
    ) -> StructureSnapshot:
        """按 id 读取结构快照本体(供效果页 3D 预览复用 layout-confirm 同一份几何)。"""
        row = self._get_public_structure_snapshot(snapshot_id)
        return self._to_structure_snapshot(row)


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
