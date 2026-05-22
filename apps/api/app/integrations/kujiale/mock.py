import json
from copy import deepcopy
from pathlib import Path
from typing import Any

from app.integrations.kujiale.schemas import (
    KujialeFloorPlan,
    KujialeFloorPlanDetail,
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
            item for item in structure_infos if _is_mapping(item) and item.get("tp") == "room"
        )
    ]
    walls = [
        item
        for item in structure_infos
        if _is_mapping(item) and item.get("tp") == "wall"
    ]
    openings = [
        item
        for item in structure_infos
        if _is_mapping(item) and item.get("tp") in {"opening", "door", "window"}
    ]
    elements = [
        item
        for item in structure_infos
        if _is_mapping(item)
        and item.get("tp") not in {"wall", "room", "opening", "door", "window"}
    ]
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
            return _load_mock_meshes()[plan_id]
        except KeyError:
            raise KeyError(plan_id) from None
