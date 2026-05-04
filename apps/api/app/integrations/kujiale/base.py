from typing import Protocol

from app.integrations.kujiale.schemas import (
    KujialeFloorPlan,
    KujialeFloorPlanDetail,
    KujialeStructureMesh,
)


class KujialeAdapter(Protocol):
    def search_floorplans(
        self,
        city: str,
        community: str,
        keyword: str | None = None,
    ) -> list[KujialeFloorPlan]:
        ...

    def get_floorplan(self, plan_id: str) -> KujialeFloorPlanDetail:
        ...

    def get_structure_mesh(self, plan_id: str) -> KujialeStructureMesh:
        ...
