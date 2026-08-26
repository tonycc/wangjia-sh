from typing import Protocol

from app.domains.floorplans.schemas import (
    FloorPlanAreaCatalog,
    FloorPlanCommunitySearchResult,
)
from app.integrations.kujiale.schemas import (
    KujialeFloorPlanDetail,
    KujialeFloorPlanSearchPage,
    KujialeStructureMesh,
)


class KujialeAdapter(Protocol):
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
    ) -> KujialeFloorPlanSearchPage:
        ...

    def get_floorplan(self, plan_id: str) -> KujialeFloorPlanDetail:
        ...

    def get_structure_mesh(self, plan_id: str) -> KujialeStructureMesh:
        ...

    def list_areas(self) -> FloorPlanAreaCatalog:
        ...

    def search_communities(
        self, area_id: int, keyword: str
    ) -> list[FloorPlanCommunitySearchResult]:
        ...

    def create_design(self, plan_id: str) -> str:
        ...
