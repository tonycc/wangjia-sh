from app.integrations.kujiale.schemas import (
    KujialeFloorPlan,
    KujialeFloorPlanDetail,
    KujialeStructureMesh,
)

MOCK_FLOORPLANS = [
    KujialeFloorPlanDetail(
        plan_id="kjl-sz-sunshine-a2",
        city="深圳",
        community_name="阳光花园",
        name="阳光花园 A2 户型",
        area_square_meters=89.50,
        room_summary="3室2厅1卫",
        thumbnail_url="mock://kujiale/floorplans/kjl-sz-sunshine-a2/thumb.jpg",
        raw_snapshot_url="mock://kujiale/floorplans/kjl-sz-sunshine-a2/raw.json",
    ),
    KujialeFloorPlanDetail(
        plan_id="kjl-sz-sunshine-b1",
        city="深圳",
        community_name="阳光花园",
        name="阳光花园 B1 户型",
        area_square_meters=112.30,
        room_summary="3室2厅2卫",
        thumbnail_url="mock://kujiale/floorplans/kjl-sz-sunshine-b1/thumb.jpg",
        raw_snapshot_url="mock://kujiale/floorplans/kjl-sz-sunshine-b1/raw.json",
    ),
]

MOCK_MESHES = {
    "kjl-sz-sunshine-a2": KujialeStructureMesh(
        plan_id="kjl-sz-sunshine-a2",
        roomInfoList=[
            {"roomId": "living-room", "name": "客餐厅", "roomType": "living_room", "area": 28.4},
            {"roomId": "master-bedroom", "name": "主卧", "roomType": "bedroom", "area": 15.2},
        ],
        wallProfile=[
            {"wallId": "wall-1", "start": [0, 0], "end": [6400, 0], "thickness": 200},
            {"wallId": "wall-2", "start": [6400, 0], "end": [6400, 5200], "thickness": 200},
        ],
        holeInfoList=[
            {"holeId": "door-1", "type": "door", "wallId": "wall-1", "width": 900},
            {"holeId": "window-1", "type": "window", "wallId": "wall-2", "width": 1600},
        ],
        elementMeshInfoList=[
            {"elementId": "column-1", "type": "column", "roomId": "living-room"},
            {"elementId": "beam-1", "type": "beam", "roomId": "master-bedroom"},
        ],
        raw_snapshot_url="mock://kujiale/floorplans/kjl-sz-sunshine-a2/mesh.json",
    ),
    "kjl-sz-sunshine-b1": KujialeStructureMesh(
        plan_id="kjl-sz-sunshine-b1",
        roomInfoList=[
            {"roomId": "living-room", "name": "客厅", "roomType": "living_room", "area": 31.6},
            {"roomId": "master-bedroom", "name": "主卧", "roomType": "bedroom", "area": 17.8},
        ],
        wallProfile=[
            {"wallId": "wall-1", "start": [0, 0], "end": [7200, 0], "thickness": 200},
            {"wallId": "wall-2", "start": [7200, 0], "end": [7200, 5800], "thickness": 200},
        ],
        holeInfoList=[
            {"holeId": "door-1", "type": "door", "wallId": "wall-1", "width": 900},
            {"holeId": "window-1", "type": "window", "wallId": "wall-2", "width": 1800},
        ],
        elementMeshInfoList=[
            {"elementId": "column-1", "type": "column", "roomId": "living-room"},
            {"elementId": "beam-1", "type": "beam", "roomId": "master-bedroom"},
        ],
        raw_snapshot_url="mock://kujiale/floorplans/kjl-sz-sunshine-b1/mesh.json",
    ),
}


class MockKujialeAdapter:
    def search_floorplans(
        self,
        city: str,
        community: str,
        keyword: str | None = None,
    ) -> list[KujialeFloorPlan]:
        city_query = city.strip()
        community_query = community.strip()
        keyword_query = keyword.strip().casefold() if keyword else ""

        results: list[KujialeFloorPlan] = []
        for plan in MOCK_FLOORPLANS:
            if plan.city != city_query:
                continue
            if community_query not in plan.community_name:
                continue
            if keyword_query and (
                keyword_query not in plan.name.casefold()
                and keyword_query not in plan.room_summary.casefold()
            ):
                continue
            results.append(
                KujialeFloorPlan(
                    plan_id=plan.plan_id,
                    city=plan.city,
                    community_name=plan.community_name,
                    name=plan.name,
                    area_square_meters=plan.area_square_meters,
                    room_summary=plan.room_summary,
                    thumbnail_url=plan.thumbnail_url,
                )
            )
        return results

    def get_floorplan(self, plan_id: str) -> KujialeFloorPlanDetail:
        for plan in MOCK_FLOORPLANS:
            if plan.plan_id == plan_id:
                return plan
        raise KeyError(plan_id)

    def get_structure_mesh(self, plan_id: str) -> KujialeStructureMesh:
        try:
            return MOCK_MESHES[plan_id]
        except KeyError:
            raise KeyError(plan_id) from None
