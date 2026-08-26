import json
from pathlib import Path

import pytest

from app.integrations.kujiale import mock as kujiale_mock
from app.integrations.kujiale.base import KujialeAdapter
from app.integrations.kujiale.mock import MockKujialeAdapter
from app.integrations.kujiale.schemas import (
    KujialeFloorPlan,
    KujialeFloorPlanDetail,
    KujialeStructureMesh,
)


def test_mock_search_returns_stable_floorplan_ids() -> None:
    adapter: KujialeAdapter = MockKujialeAdapter()

    page = adapter.search_floorplans(city="深圳", community="阳光花园", keyword=None)

    assert page.total == 2
    assert [result.plan_id for result in page.items] == [
        "kjl-sz-sunshine-a2",
        "kjl-sz-sunshine-b1",
    ]
    assert all(isinstance(result, KujialeFloorPlan) for result in page.items)


def test_schema_imports_are_available_for_adapter_contract() -> None:
    assert KujialeFloorPlan is not None
    assert KujialeFloorPlanDetail is not None
    assert KujialeStructureMesh is not None


def test_mock_search_filters_by_keyword_case_insensitively() -> None:
    adapter = MockKujialeAdapter()

    page = adapter.search_floorplans(city="深圳", community="阳光花园", keyword="a2")

    assert [result.plan_id for result in page.items] == ["kjl-sz-sunshine-a2"]


def test_mock_get_floorplan_returns_detail() -> None:
    adapter = MockKujialeAdapter()

    detail = adapter.get_floorplan("kjl-sz-sunshine-a2")

    assert isinstance(detail, KujialeFloorPlanDetail)
    assert detail.plan_id == "kjl-sz-sunshine-a2"
    assert detail.name == "阳光花园 A2 户型"


def test_mock_get_structure_mesh_returns_provider_shaped_sections() -> None:
    adapter = MockKujialeAdapter()

    mesh = adapter.get_structure_mesh("kjl-sz-sunshine-a2")

    assert isinstance(mesh, KujialeStructureMesh)
    assert mesh.roomInfoList
    assert mesh.wallProfile
    assert mesh.holeInfoList
    assert mesh.elementMeshInfoList
    assert all("roomContour" in room for room in mesh.roomInfoList)
    assert all("displayOrder" in room for room in mesh.roomInfoList)


def test_mock_curved_wall_is_attached_to_left_wall() -> None:
    adapter = MockKujialeAdapter()

    mesh = adapter.get_structure_mesh("kjl-sz-sunshine-a2")
    line_walls = [
        wall["location"]
        for wall in mesh.wallProfile
        if wall.get("location", {}).get("tp") == "LS2"
    ]
    vertical_walls = [
        wall
        for wall in line_walls
        if wall["p0"]["x"] == wall["p1"]["x"]
    ]
    left_wall = min(vertical_walls, key=lambda wall: wall["p0"]["x"])
    left_wall_x = left_wall["p0"]["x"]
    left_wall_min_y = min(left_wall["p0"]["y"], left_wall["p1"]["y"])
    left_wall_max_y = max(left_wall["p0"]["y"], left_wall["p1"]["y"])
    expected_center_y = (left_wall_min_y + left_wall_max_y) / 2
    expected_radius = (left_wall_max_y - left_wall_min_y) / 2

    arc_walls = [
        wall["location"]
        for wall in mesh.wallProfile
        if wall.get("location", {}).get("tp") == "ARC2"
    ]

    assert arc_walls
    for arc_wall in arc_walls:
        assert arc_wall["circle"]["c"]["x"] == pytest.approx(left_wall_x)
        assert arc_wall["circle"]["c"]["y"] == pytest.approx(expected_center_y)
        assert arc_wall["circle"]["r"] == pytest.approx(expected_radius)


def test_mock_meshes_are_loaded_from_external_json_file() -> None:
    mesh_path = Path(kujiale_mock.__file__).with_name("mock_meshes.json")
    source = Path(kujiale_mock.__file__).read_text(encoding="utf-8")

    assert mesh_path.exists()
    assert "MOCK_MESHES = {" not in source
    json.loads(mesh_path.read_text(encoding="utf-8"))
    loaded_meshes = kujiale_mock._load_mock_meshes()
    assert sorted(loaded_meshes) == ["kjl-sz-sunshine-a2", "kjl-sz-sunshine-b1"]
    assert all(mesh.roomInfoList for mesh in loaded_meshes.values())


def test_mock_structure_mesh_reflects_json_file_updates(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    mesh_path = tmp_path / "mock_meshes.json"

    def write_mesh(room_name: str) -> None:
        mesh_path.write_text(
            json.dumps(
                {
                    "dynamic-plan": {
                        "plan_id": "dynamic-plan",
                        "roomInfoList": [
                            {
                                "roomId": "room-1",
                                "name": room_name,
                                "roomType": "bedroom",
                                "area": 8.0,
                                "displayOrder": 0,
                                "roomContour": {
                                    "curves": [
                                        {
                                            "tp": "LS2",
                                            "p0": {"x": 0, "y": 0},
                                            "p1": {"x": 100, "y": 0},
                                        },
                                        {
                                            "tp": "LS2",
                                            "p0": {"x": 100, "y": 0},
                                            "p1": {"x": 100, "y": 100},
                                        },
                                    ],
                                },
                            }
                        ],
                        "wallProfile": [],
                        "holeInfoList": [],
                        "elementMeshInfoList": [],
                        "raw_snapshot_url": "mock://dynamic-plan/mesh.json",
                    }
                }
            ),
            encoding="utf-8",
        )

    monkeypatch.setattr(kujiale_mock, "MOCK_MESHES_PATH", mesh_path)
    adapter = MockKujialeAdapter()

    write_mesh("旧名称")
    assert adapter.get_structure_mesh("dynamic-plan").roomInfoList[0]["name"] == "旧名称"

    write_mesh("新名称")
    assert adapter.get_structure_mesh("dynamic-plan").roomInfoList[0]["name"] == "新名称"


def test_mock_raises_key_error_for_unknown_plan_id() -> None:
    adapter = MockKujialeAdapter()

    with pytest.raises(KeyError):
        adapter.get_floorplan("not-found")

    with pytest.raises(KeyError):
        adapter.get_structure_mesh("not-found")


def test_mock_list_areas_returns_provinces_with_cities() -> None:
    adapter = MockKujialeAdapter()

    catalog = adapter.list_areas()

    assert len(catalog.provinces) >= 2
    for province in catalog.provinces:
        assert province.id > 0
        assert province.name
        assert province.cities
        for city in province.cities:
            assert city.id > 0
            assert city.name


def test_mock_search_communities_returns_matching_results() -> None:
    adapter = MockKujialeAdapter()

    results = adapter.search_communities(area_id=440300, keyword="阳光")

    assert len(results) >= 1
    assert results[0].community_id
    assert results[0].name == "阳光花园"
    assert results[0].city_id == 440300


def test_mock_search_communities_returns_empty_for_no_match() -> None:
    adapter = MockKujialeAdapter()

    results = adapter.search_communities(area_id=440300, keyword="不存在的小区")

    assert results == []


def test_mock_search_floorplans_by_area_id_and_keyword() -> None:
    """平台模式：仅 area_id + keyword（无 city/community）应命中 mock 户型。"""
    adapter = MockKujialeAdapter()

    page = adapter.search_floorplans(area_id=440300, keyword="阳光")

    assert page.total == 2
    assert [item.plan_id for item in page.items] == [
        "kjl-sz-sunshine-a2",
        "kjl-sz-sunshine-b1",
    ]


def test_mock_search_floorplans_area_id_keyword_filters_name() -> None:
    adapter = MockKujialeAdapter()

    page = adapter.search_floorplans(area_id=440300, keyword="A2")

    assert [item.plan_id for item in page.items] == ["kjl-sz-sunshine-a2"]


def test_mock_search_floorplans_unknown_area_id_returns_empty() -> None:
    adapter = MockKujialeAdapter()

    page = adapter.search_floorplans(area_id=999999, keyword="阳光")

    assert page.total == 0
    assert page.items == []
