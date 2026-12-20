"""Local DB cache for Kujiale API responses."""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from app.db import models as db_models
from app.domains.floorplans.openings import canonical_openings
from app.domains.floorplans.room_contours import canonical_room_contours
from app.domains.floorplans.schemas import FloorPlanCommunitySearchResult
from app.integrations.kujiale.schemas import (
    KujialeFloorPlan,
    KujialeFloorPlanDetail,
    KujialeStructureMesh,
)


class KujialeCache:
    def __init__(self, db: Session) -> None:
        self._db = db

    # ------------------------------------------------------------------
    # Communities
    # ------------------------------------------------------------------

    def get_communities(
        self, city_id: int, keyword: str
    ) -> list[FloorPlanCommunitySearchResult] | None:
        rows = self._db.scalars(
            select(db_models.KujialeCommunity)
            .where(db_models.KujialeCommunity.city_id == city_id)
            .where(db_models.KujialeCommunity.name.contains(keyword))
        ).all()
        if not rows:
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
            for r in rows
        ]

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
        for c in communities:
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
                community_name=r.community.name if r.community else "",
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
            community_name=row.community.name if row.community else "",
            name=row.name,
            area_square_meters=float(row.area_square_meters),
            room_summary=row.room_summary,
            thumbnail_url=row.thumbnail_url,
            community_id=row.community_id,
            province=row.province,
        )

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
        for fp in floorplans:
            safe_community_id = self._known_community_id(fp.community_id)
            values = {"plan_id": fp.plan_id, "community_id": safe_community_id,
                      "name": fp.name, "area_square_meters": fp.area_square_meters,
                      "room_summary": fp.room_summary, "thumbnail_url": fp.thumbnail_url,
                      "province": fp.province, "city": fp.city}
            update = {k: v for k, v in values.items() if k != "plan_id"}
            if not safe_community_id:
                update.pop("community_id")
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
        """结构取回后长期使用本地数据，不按时间过期；早期格式的门窗在读取时统一。"""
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
            holeInfoList=canonical_openings(row.openings),
            elementMeshInfoList=row.elements or [],
        )

    def save_structure(self, plan_id: str, mesh: KujialeStructureMesh) -> KujialeStructureMesh:
        """统一轮廓起点和门窗格式后入库，并返回实际入库的结构。"""
        mesh = mesh.model_copy(
            update={
                "roomInfoList": canonical_room_contours(mesh.roomInfoList),
                "holeInfoList": canonical_openings(mesh.holeInfoList),
            }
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
