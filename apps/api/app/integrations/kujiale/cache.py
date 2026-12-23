"""Local DB cache for Kujiale API responses.

小区搜索另用 Redis 记录「哪个城市的哪个关键词完整查询过、返回了哪些小区」；小区内容仍以
kujiale_communities 表为准。Redis 不可用时按未缓存处理，直接请求酷家乐。
"""

from __future__ import annotations

import hashlib
import json
import logging
from datetime import UTC, datetime

from redis import Redis
from redis.exceptions import RedisError
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db import models as db_models
from app.domains.floorplans.room_contours import canonical_room_contours
from app.domains.floorplans.schemas import FloorPlanCommunitySearchResult
from app.integrations.kujiale.schemas import (
    KujialeFloorPlan,
    KujialeFloorPlanDetail,
    KujialeStructureMesh,
)

logger = logging.getLogger(__name__)
_COMMUNITY_SEARCH_PREFIX = "kujiale:community-search:"
# 有效期内酷家乐新增的小区搜不到，因此不宜过长。
COMMUNITY_SEARCH_TTL_SECONDS = 24 * 60 * 60
_redis_client: Redis | None = None


def _get_redis() -> Redis:
    global _redis_client
    if _redis_client is None:
        _redis_client = Redis.from_url(
            get_settings().redis_url,
            socket_connect_timeout=1,
            socket_timeout=1,
        )
    return _redis_client


def _community_search_key(source: str, area_id: int, keyword: str) -> str:
    # 关键词由用户输入且长度不限，取摘要以固定键长。
    digest = hashlib.sha256(keyword.encode()).hexdigest()
    return f"{_COMMUNITY_SEARCH_PREFIX}{source}:{area_id}:{digest}"


class KujialeCache:
    def __init__(self, db: Session) -> None:
        self._db = db

    # ------------------------------------------------------------------
    # Communities
    # ------------------------------------------------------------------

    def get_communities(
        self, *, source: str, area_id: int, keyword: str
    ) -> list[FloorPlanCommunitySearchResult] | None:
        """返回同一来源、城市、关键词上次完整查询的结果；没有查过或已过期时返回 None。

        不能按名称在表里模糊匹配：表中只有别的关键词带回来的部分小区，无法判断是否齐全。
        """
        try:
            stored = _get_redis().get(_community_search_key(source, area_id, keyword))
        except RedisError:
            logger.warning("community search cache read failed, querying Kujiale")
            return None
        if stored is None:
            return None
        community_ids: list[str] = json.loads(stored)
        rows_by_id = {
            row.community_id: row
            for row in self._db.scalars(
                select(db_models.KujialeCommunity).where(
                    db_models.KujialeCommunity.community_id.in_(community_ids)
                )
            )
        }
        # 表中缺行（写入未提交、数据被清理）时结果不再完整。
        if len(rows_by_id) != len(community_ids):
            return None
        return [
            FloorPlanCommunitySearchResult(
                community_id=r.community_id,
                name=r.name,
                province_id=r.province_id,
                province_name=r.province_name,
                city_id=r.city_id,
                city_name=r.city_name,
                region_id=r.region_id,
                region_name=r.region_name,
            )
            for r in (rows_by_id[community_id] for community_id in community_ids)
        ]

    def save_community_search(
        self,
        communities: list[FloorPlanCommunitySearchResult],
        *,
        source: str,
        area_id: int,
        keyword: str,
    ) -> None:
        """记录一次成功的完整查询；小区内容须已由 save_communities 写入。"""
        community_ids = [c.community_id for c in communities]
        # 上游可能缺 id；空的或重复的 id 在表中共用一行，无法还原原结果，不缓存。
        if not all(community_ids) or len(set(community_ids)) != len(community_ids):
            return
        try:
            _get_redis().set(
                _community_search_key(source, area_id, keyword),
                json.dumps(community_ids),
                ex=COMMUNITY_SEARCH_TTL_SECONDS,
            )
        except RedisError:
            logger.warning("community search cache write failed")

    def get_community_by_id(
        self, community_id: str
    ) -> FloorPlanCommunitySearchResult | None:
        row = self._db.scalars(
            select(db_models.KujialeCommunity).where(
                db_models.KujialeCommunity.community_id == community_id
            )
        ).first()
        if row is None:
            return None
        return FloorPlanCommunitySearchResult(
            community_id=row.community_id,
            name=row.name,
            province_id=row.province_id,
            province_name=row.province_name,
            city_id=row.city_id,
            city_name=row.city_name,
            region_id=row.region_id,
            region_name=row.region_name,
        )

    def save_communities(
        self, communities: list[FloorPlanCommunitySearchResult]
    ) -> None:
        insert = pg_insert if self._db.get_bind().dialect.name == "postgresql" else sqlite_insert
        # 不同关键词的结果会重叠，按固定顺序写入，避免并发搜索互相死锁。
        for c in sorted(communities, key=lambda item: item.community_id):
            values = c.model_dump()
            statement = insert(db_models.KujialeCommunity).values(**values)
            self._db.execute(statement.on_conflict_do_update(
                index_elements=["community_id"],
                set_={**{k: v for k, v in values.items() if k != "community_id"},
                      "updated_at": datetime.now(UTC)},
            ))
        self._db.flush()
        self._db.expire_all()

    # ------------------------------------------------------------------
    # Floorplans
    # ------------------------------------------------------------------

    def get_floorplans_by_community(
        self, community_id: str
    ) -> list[KujialeFloorPlan] | None:
        rows = self._db.scalars(
            select(db_models.KujialeFloorplan).where(
                db_models.KujialeFloorplan.community_id == community_id
            )
        ).all()
        if not rows:
            return None
        return [
            KujialeFloorPlan(
                plan_id=r.plan_id,
                city=r.city or "",
                community_name=self._community_name(r),
                name=r.name,
                area_square_meters=float(r.area_square_meters),
                room_summary=r.room_summary,
                thumbnail_url=r.thumbnail_url,
                community_id=r.community_id,
                province=r.province,
            )
            for r in rows
        ]

    def get_floorplan_by_plan_id(self, plan_id: str) -> KujialeFloorPlanDetail | None:
        """OPT3-5 #12:按 plan_id 命中已缓存的户型摘要,免重复打 Kujiale API。"""
        row = self._db.scalar(
            select(db_models.KujialeFloorplan).where(
                db_models.KujialeFloorplan.plan_id == plan_id
            )
        )
        if row is None:
            return None
        return KujialeFloorPlanDetail(
            plan_id=row.plan_id,
            city=row.city or "",
            community_name=self._community_name(row),
            name=row.name,
            area_square_meters=float(row.area_square_meters),
            room_summary=row.room_summary,
            thumbnail_url=row.thumbnail_url,
            community_id=row.community_id,
            province=row.province,
        )

    @staticmethod
    def _community_name(row: db_models.KujialeFloorplan) -> str:
        return row.community_name or (row.community.name if row.community else "")

    def _known_community_id(self, community_id: str | None) -> str | None:
        if not community_id:
            return None
        known = self._db.scalar(
            select(db_models.KujialeCommunity.community_id).where(
                db_models.KujialeCommunity.community_id == community_id
            )
        )
        return community_id if known else None

    def save_floorplans(self, floorplans: list[KujialeFloorPlan]) -> None:
        insert = pg_insert if self._db.get_bind().dialect.name == "postgresql" else sqlite_insert
        # 与小区一样按固定顺序写入，避免并发搜索互相死锁。
        for fp in sorted(floorplans, key=lambda item: item.plan_id):
            safe_community_id = self._known_community_id(fp.community_id)
            values = {"plan_id": fp.plan_id, "community_id": safe_community_id,
                      "community_name": fp.community_name or None,
                      "name": fp.name, "area_square_meters": fp.area_square_meters,
                      "room_summary": fp.room_summary, "thumbnail_url": fp.thumbnail_url,
                      "province": fp.province, "city": fp.city}
            update = {k: v for k, v in values.items() if k != "plan_id"}
            if not safe_community_id:
                update.pop("community_id")
            if not fp.community_name:
                update.pop("community_name")
            statement = insert(db_models.KujialeFloorplan).values(**values)
            self._db.execute(statement.on_conflict_do_update(
                index_elements=["plan_id"], set_={**update, "updated_at": datetime.now(UTC)},
            ))
        self._db.flush()
        self._db.expire_all()

    # ------------------------------------------------------------------
    # Design ID
    # ------------------------------------------------------------------

    def get_design_id(self, plan_id: str) -> str | None:
        row = self._db.scalars(
            select(db_models.KujialeFloorplan).where(
                db_models.KujialeFloorplan.plan_id == plan_id
            )
        ).first()
        return row.design_id if row else None

    def save_design_id(self, plan_id: str, design_id: str) -> None:
        insert = pg_insert if self._db.get_bind().dialect.name == "postgresql" else sqlite_insert
        statement = insert(db_models.KujialeFloorplan).values(
            plan_id=plan_id, name="", area_square_meters=0, design_id=design_id,
        )
        self._db.execute(statement.on_conflict_do_update(
            index_elements=["plan_id"],
            set_={"design_id": design_id, "updated_at": datetime.now(UTC)},
        ))
        self._db.flush()
        self._db.expire_all()

    # ------------------------------------------------------------------
    # Structure
    # ------------------------------------------------------------------

    def get_structure(self, plan_id: str) -> KujialeStructureMesh | None:
        """结构取回后长期使用本地数据，不按时间过期。"""
        row = self._db.scalars(
            select(db_models.KujialeStructure).where(
                db_models.KujialeStructure.plan_id == plan_id
            )
        ).first()
        if not row:
            return None
        return KujialeStructureMesh(
            plan_id=plan_id,
            roomInfoList=row.rooms or [],
            wallProfile=row.walls or [],
            holeInfoList=row.openings or [],
            elementMeshInfoList=row.elements or [],
        )

    def save_structure(self, plan_id: str, mesh: KujialeStructureMesh) -> KujialeStructureMesh:
        """统一轮廓起点后入库，并返回实际入库的结构。"""
        mesh = mesh.model_copy(
            update={"roomInfoList": canonical_room_contours(mesh.roomInfoList)}
        )
        existing = self._db.scalars(
            select(db_models.KujialeStructure).where(
                db_models.KujialeStructure.plan_id == plan_id
            )
        ).first()
        if existing:
            existing.updated_at = datetime.now(UTC)
            existing.rooms = mesh.roomInfoList
            existing.walls = mesh.wallProfile
            existing.openings = mesh.holeInfoList
            existing.elements = mesh.elementMeshInfoList
        else:
            fp_row = self._db.scalars(
                select(db_models.KujialeFloorplan).where(
                    db_models.KujialeFloorplan.plan_id == plan_id
                )
            ).first()
            if not fp_row:
                self._db.add(
                    db_models.KujialeFloorplan(
                        plan_id=plan_id,
                        name="",
                        area_square_meters=0,
                    )
                )
                self._db.flush()
            self._db.add(
                db_models.KujialeStructure(
                    plan_id=plan_id,
                    rooms=mesh.roomInfoList,
                    walls=mesh.wallProfile,
                    openings=mesh.holeInfoList,
                    elements=mesh.elementMeshInfoList,
                )
            )
        self._db.flush()
        return mesh
