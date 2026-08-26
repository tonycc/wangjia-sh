import json
from copy import deepcopy
from pathlib import Path
from typing import Any

from app.domains.floorplans.openings import normalize_opening_payload, opening_raw_type
from app.domains.floorplans.schemas import (
    FloorPlanAreaCatalog,
    FloorPlanCity,
    FloorPlanCommunitySearchResult,
    FloorPlanProvince,
)
from app.integrations.kujiale.schemas import (
    KujialeFloorPlan,
    KujialeFloorPlanDetail,
    KujialeFloorPlanSearchPage,
    KujialeStructureMesh,
)

MOCK_MESHES_PATH = Path(__file__).with_name("mock_meshes.json")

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


def _known_plan_ids() -> list[str]:
    return [plan.plan_id for plan in MOCK_FLOORPLANS]


def _is_mapping(value: Any) -> bool:
    return isinstance(value, dict)


def _is_mesh_payload(value: Any) -> bool:
    return _is_mapping(value) and any(
        key in value
        for key in [
            "roomInfoList",
            "wallProfile",
            "holeInfoList",
            "elementMeshInfoList",
        ]
    )


def _is_provider_envelope(value: Any) -> bool:
    return (
        _is_mapping(value)
        and _is_mapping(value.get("d"))
        and isinstance(value["d"].get("structureInfos"), list)
    )


def _to_string(value: Any, fallback: str) -> str:
    return value.strip() if isinstance(value, str) and value.strip() else fallback


def _to_provider_room(info: dict[str, Any], index: int) -> dict[str, Any]:
    contour = info.get("roomContour") or info.get("geomLoop2d")
    return {
        "roomId": _to_string(info.get("id"), f"room-{index + 1}"),
        "name": _to_string(info.get("roomName") or info.get("name"), "未命名空间"),
        "roomType": _to_string(info.get("roomType"), "unknown"),
        "area": info.get("area"),
        "displayOrder": index,
        "roomContour": contour,
    }


def _provider_envelope_to_mesh_payload(
    payload: dict[str, Any],
    plan_id: str,
) -> dict[str, Any]:
    structure_infos = payload["d"]["structureInfos"]
    rooms = [
        _to_provider_room(info, index)
        for index, info in enumerate(
            item
            for item in structure_infos
            if _is_mapping(item)
            and str(opening_raw_type(item) or "").casefold() == "room"
        )
    ]
    walls = [
        item
        for item in structure_infos
        if _is_mapping(item)
        and str(opening_raw_type(item) or "").casefold() == "wall"
    ]
    openings: list[dict[str, Any]] = []
    elements: list[dict[str, Any]] = []
    for item in structure_infos:
        if not _is_mapping(item):
            continue
        item_type = str(opening_raw_type(item) or "").casefold()
        if item_type in {"wall", "room"}:
            continue
        normalized = normalize_opening_payload(item)
        if normalized is not None:
            openings.append(normalized)
        else:
            elements.append(item)
    return {
        "plan_id": plan_id,
        "roomInfoList": rooms,
        "wallProfile": walls,
        "holeInfoList": openings,
        "elementMeshInfoList": elements,
        "raw_snapshot_url": f"mock://kujiale/floorplans/{plan_id}/mesh.json",
    }


def _mesh_payload_with_plan_id(payload: dict[str, Any], plan_id: str) -> dict[str, Any]:
    mesh_payload = deepcopy(payload)
    mesh_payload.setdefault("plan_id", plan_id)
    mesh_payload.setdefault("raw_snapshot_url", f"mock://kujiale/floorplans/{plan_id}/mesh.json")
    return mesh_payload


def _payload_to_meshes(raw_meshes: Any) -> dict[str, KujialeStructureMesh]:
    if _is_provider_envelope(raw_meshes):
        return {
            plan_id: KujialeStructureMesh(
                **_provider_envelope_to_mesh_payload(raw_meshes, plan_id)
            )
            for plan_id in _known_plan_ids()
        }

    if _is_mesh_payload(raw_meshes):
        plan_id = _to_string(raw_meshes.get("plan_id"), _known_plan_ids()[0])
        return {
            plan_id: KujialeStructureMesh(
                **_mesh_payload_with_plan_id(raw_meshes, plan_id)
            )
        }

    if not _is_mapping(raw_meshes):
        raise TypeError("mock mesh data must be an object")

    meshes: dict[str, KujialeStructureMesh] = {}
    for plan_id, payload in raw_meshes.items():
        if not _is_mapping(payload):
            continue
        if _is_provider_envelope(payload):
            meshes[str(plan_id)] = KujialeStructureMesh(
                **_provider_envelope_to_mesh_payload(payload, str(plan_id))
            )
            continue
        if _is_mesh_payload(payload):
            meshes[str(plan_id)] = KujialeStructureMesh(
                **_mesh_payload_with_plan_id(payload, str(plan_id))
            )

    if not meshes:
        raise ValueError("mock mesh data does not contain any supported mesh payload")

    return meshes


def _load_mock_meshes() -> dict[str, KujialeStructureMesh]:
    raw_meshes = json.loads(MOCK_MESHES_PATH.read_text(encoding="utf-8"))
    return _payload_to_meshes(raw_meshes)


MOCK_AREA_CATALOG = FloorPlanAreaCatalog(
    provinces=[
        FloorPlanProvince(
            id=440000,
            name="广东省",
            cities=[
                FloorPlanCity(id=440100, name="广州市"),
                FloorPlanCity(id=440300, name="深圳市"),
            ],
        ),
        FloorPlanProvince(
            id=310000,
            name="上海市",
            cities=[
                FloorPlanCity(id=310100, name="上海市"),
            ],
        ),
    ],
)

# area_id → 城市名，供 mock 户型搜索对齐真实「area_id + keyword」流程。
MOCK_AREA_ID_TO_CITY: dict[int, str] = {
    city.id: city.name
    for province in MOCK_AREA_CATALOG.provinces
    for city in province.cities
}
# 深圳 mock 户型使用「深圳」而非「深圳市」
MOCK_AREA_ID_TO_CITY[440300] = "深圳"

MOCK_COMMUNITIES = [
    FloorPlanCommunitySearchResult(
        community_id="community-sz-sunshine",
        name="阳光花园",
        province_id=440000,
        province_name="广东省",
        city_id=440300,
        city_name="深圳市",
        region_id=440305,
        region_name="南山区",
    ),
    FloorPlanCommunitySearchResult(
        community_id="community-sz-starlight",
        name="星光小区",
        province_id=440000,
        province_name="广东省",
        city_id=440300,
        city_name="深圳市",
        region_id=440304,
        region_name="福田区",
    ),
    FloorPlanCommunitySearchResult(
        community_id="community-gz-sunshine",
        name="阳光城",
        province_id=440000,
        province_name="广东省",
        city_id=440100,
        city_name="广州市",
        region_id=440106,
        region_name="天河区",
    ),
]


class MockKujialeAdapter:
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
        # area_id 为权威城市范围；有 area_id 时忽略 city 差异（如「深圳市」vs「深圳」）。
        if area_id is not None:
            city_query = MOCK_AREA_ID_TO_CITY.get(area_id, "")
            if not city_query:
                return KujialeFloorPlanSearchPage(items=[], total=0)
        else:
            city_query = (city or "").strip()
        community_query = (community or "").strip()
        keyword_query = keyword.strip().casefold() if keyword else ""

        results: list[KujialeFloorPlan] = []
        for plan in MOCK_FLOORPLANS:
            if city_query and plan.city != city_query:
                continue
            # 平台模式：仅 area_id + keyword，不再要求 community 子串命中。
            if community_query and community_query not in plan.community_name:
                continue
            if keyword_query and (
                keyword_query not in plan.name.casefold()
                and keyword_query not in plan.room_summary.casefold()
                and keyword_query not in plan.community_name.casefold()
            ):
                continue
            # 无 keyword、无 community 时不返回全量（避免误宽搜）。
            if not keyword_query and not community_query:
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
                    community_id=getattr(plan, "community_id", None),
                )
            )
        total = len(results)
        page_items = results[start : start + num]
        return KujialeFloorPlanSearchPage(items=page_items, total=total)

    def get_floorplan(self, plan_id: str) -> KujialeFloorPlanDetail:
        for plan in MOCK_FLOORPLANS:
            if plan.plan_id == plan_id:
                return plan
        raise KeyError(plan_id)

    def get_structure_mesh(self, plan_id: str) -> KujialeStructureMesh:
        try:
            return _load_mock_meshes()[plan_id]
        except KeyError:
            raise KeyError(plan_id) from None

    def list_areas(self) -> FloorPlanAreaCatalog:
        return MOCK_AREA_CATALOG

    def search_communities(
        self, area_id: int, keyword: str
    ) -> list[FloorPlanCommunitySearchResult]:
        keyword_query = keyword.strip()
        return [
            community
            for community in MOCK_COMMUNITIES
            if community.city_id == area_id and keyword_query in community.name
        ]

    def create_design(self, plan_id: str) -> str:
        return plan_id
