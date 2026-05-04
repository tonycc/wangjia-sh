import pytest

from app.integrations.kujiale.base import KujialeAdapter
from app.integrations.kujiale.mock import MockKujialeAdapter
from app.integrations.kujiale.schemas import (
    KujialeFloorPlan,
    KujialeFloorPlanDetail,
    KujialeStructureMesh,
)


def test_mock_search_returns_stable_floorplan_ids() -> None:
    adapter: KujialeAdapter = MockKujialeAdapter()

    results = adapter.search_floorplans(city="深圳", community="阳光花园", keyword=None)

    assert [result.plan_id for result in results] == [
        "kjl-sz-sunshine-a2",
        "kjl-sz-sunshine-b1",
    ]
    assert all(isinstance(result, KujialeFloorPlan) for result in results)


def test_schema_imports_are_available_for_adapter_contract() -> None:
    assert KujialeFloorPlan is not None
    assert KujialeFloorPlanDetail is not None
    assert KujialeStructureMesh is not None


def test_mock_search_filters_by_keyword_case_insensitively() -> None:
    adapter = MockKujialeAdapter()

    results = adapter.search_floorplans(city="深圳", community="阳光花园", keyword="a2")

    assert [result.plan_id for result in results] == ["kjl-sz-sunshine-a2"]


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


def test_mock_raises_key_error_for_unknown_plan_id() -> None:
    adapter = MockKujialeAdapter()

    with pytest.raises(KeyError):
        adapter.get_floorplan("not-found")

    with pytest.raises(KeyError):
        adapter.get_structure_mesh("not-found")
