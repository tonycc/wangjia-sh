from decimal import Decimal
from uuid import uuid4

from sqlalchemy.orm import Session

from app.core.storage import Storage
from app.db import models as db_models
from app.domains.floorplans.schemas import (
    CreateSnapshotResponse,
    FloorPlanSearchResult,
    FloorPlanSnapshot,
    StructureSnapshot,
)
from app.integrations.kujiale.base import KujialeAdapter
from app.integrations.kujiale.schemas import KujialeFloorPlan


class FloorPlanNotFoundError(Exception):
    pass


class FloorPlanService:
    def __init__(
        self,
        db_session: Session,
        adapter: KujialeAdapter,
        storage: Storage | None = None,
    ) -> None:
        self.db_session = db_session
        self.adapter = adapter
        self.storage = storage

    def search_floorplans(
        self,
        city: str,
        community: str,
        keyword: str | None = None,
    ) -> list[FloorPlanSearchResult]:
        floorplans = self.adapter.search_floorplans(
            city=city,
            community=community,
            keyword=keyword,
        )
        return [self._to_search_result(floorplan) for floorplan in floorplans]

    def create_snapshots(self, plan_id: str) -> CreateSnapshotResponse:
        try:
            floorplan = self.adapter.get_floorplan(plan_id)
            mesh = self.adapter.get_structure_mesh(plan_id)
        except KeyError as error:
            self.db_session.rollback()
            raise FloorPlanNotFoundError(plan_id) from error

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

    def _to_search_result(self, floorplan: KujialeFloorPlan) -> FloorPlanSearchResult:
        return FloorPlanSearchResult(
            plan_id=floorplan.plan_id,
            city=floorplan.city,
            community_name=floorplan.community_name,
            name=floorplan.name,
            area_square_meters=floorplan.area_square_meters,
            room_summary=floorplan.room_summary,
            thumbnail_url=floorplan.thumbnail_url,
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
