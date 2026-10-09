"""Tests for RealKujialeAdapter using httpx.MockTransport (no real API calls)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

import httpx
import pytest

from app.integrations.kujiale.client import KujialeApiError
from app.integrations.kujiale.real import RealKujialeAdapter

APP_KEY = "test-app-key"
APP_SECRET = "test-app-secret"
OPENING_VARIANTS_FIXTURE = (
    Path(__file__).parents[1] / "fixtures" / "kujiale_opening_variants.json"
)


# ------------------------------------------------------------------
# Helpers
# ------------------------------------------------------------------


def _ok_response(data: Any) -> httpx.Response:
    return httpx.Response(
        200,
        json={"c": "0", "m": "", "d": data},
    )


def _error_response(code: str = "1001", message: str = "bad") -> httpx.Response:
    return httpx.Response(200, json={"c": code, "m": message})


def _extract_params(request: httpx.Request) -> dict[str, str]:
    parsed = urlparse(str(request.url))
    qs = parse_qs(parsed.query)
    return {k: v[0] for k, v in qs.items()}


# ------------------------------------------------------------------
# Auth params
# ------------------------------------------------------------------


class TestAuthParams:
    def test_appends_appkey_timestamp_sign(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            params = _extract_params(request)
            assert params["appkey"] == APP_KEY
            assert params["timestamp"].isdigit()
            assert len(params["sign"]) == 32  # MD5 hex digest
            return _ok_response([])

        client = httpx.Client(transport=httpx.MockTransport(handler))
        adapter = RealKujialeAdapter(
            app_key=APP_KEY, app_secret=APP_SECRET, client=client
        )
        adapter.search_floorplans(keyword="test")


# ------------------------------------------------------------------
# Community search
# ------------------------------------------------------------------


COMMUNITY_RESPONSE = [
    {
        "nationName": "中国",
        "cityName": "杭州市",
        "stateName": "浙江省",
        "obsCommunityId": "3FO4K63AMYL4",
        "stateId": 11,
        "nationId": 0,
        "commName": "绿城",
        "cityId": 175,
    },
]


class TestSearchCommunities:
    def test_maps_community_response_correctly(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            params = _extract_params(request)
            assert params["area_id"] == "175"
            assert params["keyword"] == "绿城"
            return _ok_response(COMMUNITY_RESPONSE)

        client = httpx.Client(transport=httpx.MockTransport(handler))
        adapter = RealKujialeAdapter(
            app_key=APP_KEY, app_secret=APP_SECRET, client=client
        )

        results = adapter.search_communities(area_id=175, keyword="绿城")

        assert len(results) == 1
        r = results[0]
        assert r.community_id == "3FO4K63AMYL4"
        assert r.name == "绿城"
        assert r.city_name == "杭州市"
        assert r.province_name == "浙江省"
        assert r.city_id == 175
        assert r.province_id == 11

    def test_returns_empty_for_null_data(self) -> None:
        def handler(_: httpx.Request) -> httpx.Response:
            return _ok_response(None)

        client = httpx.Client(transport=httpx.MockTransport(handler))
        adapter = RealKujialeAdapter(
            app_key=APP_KEY, app_secret=APP_SECRET, client=client
        )

        results = adapter.search_communities(area_id=999, keyword="不存在")
        assert results == []


# ------------------------------------------------------------------
# Floorplan search
# ------------------------------------------------------------------


FLOORPLAN_RESPONSE = [
    {
        "planId": "3FO3XO0QPN1B",
        "commName": "绿城",
        "name": "绿城3室2厅1厨2卫",
        "specsInfo": "3室2厅1厨2卫",
        "buildAreaFloat": 130.0,
        "imageUrl": "https://img.kujiale.com/fallback.jpg",
        "png": "https://img.kujiale.com/plan.png",
        "communityId": "COMM123",
        "stateName": "浙江省",
        "cityName": "杭州市",
    },
    {
        "planId": "PLAN002",
        "commName": "绿城桂花园",
        "specsInfo": "2室1厅1卫",
        "srcAreaFloat": 88.5,
        "withoutDimensionLine": "https://img.kujiale.com/nodim.png",
        "cityName": "杭州市",
    },
]


class TestSearchFloorplans:
    def test_maps_floorplan_response_correctly(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            params = _extract_params(request)
            assert params["keyword"] == "绿城"
            assert params["area_id"] == "175"
            assert params["start"] == "0"
            assert params["num"] == "5"
            return _ok_response(FLOORPLAN_RESPONSE)

        client = httpx.Client(transport=httpx.MockTransport(handler))
        adapter = RealKujialeAdapter(
            app_key=APP_KEY, app_secret=APP_SECRET, client=client
        )

        page = adapter.search_floorplans(
            keyword="绿城", area_id=175, start=0, num=5
        )

        assert page.total == 2
        assert len(page.items) == 2

        first = page.items[0]
        assert first.plan_id == "3FO3XO0QPN1B"
        assert first.community_name == "绿城"
        assert first.name == "绿城3室2厅1厨2卫"
        assert first.room_summary == "3室2厅1厨2卫"
        assert first.area_square_meters == 130.0
        assert first.thumbnail_url == "https://img.kujiale.com/plan.png"
        assert first.community_id == "COMM123"
        assert first.province == "浙江省"
        assert first.city == "杭州市"

    def test_fallback_fields(self) -> None:
        """When `name` / `buildAreaFloat` / `png` are missing, falls back."""

        def handler(_: httpx.Request) -> httpx.Response:
            return _ok_response(FLOORPLAN_RESPONSE)

        client = httpx.Client(transport=httpx.MockTransport(handler))
        adapter = RealKujialeAdapter(
            app_key=APP_KEY, app_secret=APP_SECRET, client=client
        )

        page = adapter.search_floorplans(keyword="绿城")

        second = page.items[1]
        assert second.plan_id == "PLAN002"
        # name falls back to commName
        assert second.name == "绿城桂花园"
        # area falls back to srcAreaFloat
        assert second.area_square_meters == 88.5
        # thumbnail falls back through png -> withoutDimensionLine
        assert second.thumbnail_url == "https://img.kujiale.com/nodim.png"
        # community_id / province missing -> None
        assert second.community_id is None
        assert second.province is None

    def test_returns_empty_for_null_data(self) -> None:
        def handler(_: httpx.Request) -> httpx.Response:
            return _ok_response(None)

        client = httpx.Client(transport=httpx.MockTransport(handler))
        adapter = RealKujialeAdapter(
            app_key=APP_KEY, app_secret=APP_SECRET, client=client
        )

        page = adapter.search_floorplans(keyword="empty")
        assert page.items == []
        assert page.total == 0

    def test_reads_total_from_paginated_payload(self) -> None:
        def handler(_: httpx.Request) -> httpx.Response:
            return _ok_response(
                {
                    "total": 3770,
                    "start": 0,
                    "num": 20,
                    "list": FLOORPLAN_RESPONSE,
                }
            )

        client = httpx.Client(transport=httpx.MockTransport(handler))
        adapter = RealKujialeAdapter(
            app_key=APP_KEY, app_secret=APP_SECRET, client=client
        )

        page = adapter.search_floorplans(keyword="保利天汇", area_id=294, start=0, num=20)
        assert page.total == 3770
        assert len(page.items) == 2

    def test_optional_params_forwarded(self) -> None:
        """community_id, spec_type, area_type appear in query string."""
        captured_params: dict[str, str] = {}

        def handler(request: httpx.Request) -> httpx.Response:
            captured_params.update(_extract_params(request))
            return _ok_response([])

        client = httpx.Client(transport=httpx.MockTransport(handler))
        adapter = RealKujialeAdapter(
            app_key=APP_KEY, app_secret=APP_SECRET, client=client
        )

        adapter.search_floorplans(
            community_id="CID1", spec_type=3, area_type=2, start=10, num=15
        )

        assert captured_params["community_id"] == "CID1"
        assert captured_params["spec_type"] == "3"
        assert captured_params["area_type"] == "2"
        assert captured_params["start"] == "10"
        assert captured_params["num"] == "15"

    def test_api_error_raised(self) -> None:
        def handler(_: httpx.Request) -> httpx.Response:
            return _error_response("1001", "参数错误")

        client = httpx.Client(transport=httpx.MockTransport(handler))
        adapter = RealKujialeAdapter(
            app_key=APP_KEY, app_secret=APP_SECRET, client=client
        )

        with pytest.raises(KujialeApiError) as exc_info:
            adapter.search_floorplans(keyword="x")
        assert exc_info.value.code == "1001"


# ------------------------------------------------------------------
# Area catalog
# ------------------------------------------------------------------


AREA_CATALOG_RESPONSE = [
    {
        "areaId": 11,
        "name": "浙江省",
        "childAreas": [
            {"areaId": 175, "name": "杭州市"},
            {"areaId": 176, "name": "宁波市"},
        ],
    },
    {
        "areaId": 12,
        "name": "江苏省",
        "childAreas": [
            {"areaId": 200, "name": "南京市"},
        ],
    },
]


class TestListAreas:
    def test_parses_cdn_catalog(self) -> None:
        def handler(_: httpx.Request) -> httpx.Response:
            return httpx.Response(200, json=AREA_CATALOG_RESPONSE)

        client = httpx.Client(transport=httpx.MockTransport(handler))
        adapter = RealKujialeAdapter(
            app_key=APP_KEY, app_secret=APP_SECRET, client=client
        )

        catalog = adapter.list_areas()

        assert len(catalog.provinces) == 2
        zj = catalog.provinces[0]
        assert zj.id == 11
        assert zj.name == "浙江省"
        assert len(zj.cities) == 2
        assert zj.cities[0].id == 175
        assert zj.cities[0].name == "杭州市"


# ------------------------------------------------------------------
# get_floorplan
# ------------------------------------------------------------------


STRUCTURE_INFOS_RESPONSE: dict[str, Any] = {
    "structureInfos": [
        {
            "tp": "wall",
            "id": "835",
            "location": {"tp": "LS2", "p0": {"x": 0, "y": 0}, "p1": {"x": 100, "y": 0}},
            "thickness": 240.0,
        },
        {
            "tp": "room",
            "id": "843",
            "roomName": "客厅",
            "roomType": "living_room",
            "area": 35.84,
            "roomContour": {
                "curves": [{"tp": "LS2", "p0": {"x": 0, "y": 0}, "p1": {"x": 100, "y": 0}}]
            },
        },
        {
            "tp": "room",
            "id": "844",
            "name": "主卧",
            "roomType": "master_bedroom",
            "area": 18.5,
        },
        {
            "tp": "door",
            "id": "77786",
            "segmentInfos": [],
            "doorType": 1,
        },
        {
            "tp": "window",
            "id": "77787",
            "segmentInfos": [],
            "windowType": 1,
        },
        {
            "tp": "opening",
            "id": "890",
            "hostId": "838",
            "segmentInfos": [],
        },
        {
            "tp": "pillar",
            "id": "869",
            "geomLoop2d": {"curves": []},
            "pillarType": "pillar",
        },
    ],
}


class TestGetFloorplan:
    def test_returns_cached_plan_after_search(self) -> None:
        """After search_floorplans, get_floorplan returns cached data."""

        def handler(request: httpx.Request) -> httpx.Response:
            return _ok_response(FLOORPLAN_RESPONSE)

        client = httpx.Client(transport=httpx.MockTransport(handler))
        adapter = RealKujialeAdapter(
            app_key=APP_KEY, app_secret=APP_SECRET, client=client
        )

        # search first to populate the cache
        adapter.search_floorplans(keyword="绿城")
        detail = adapter.get_floorplan("3FO3XO0QPN1B")

        assert detail.plan_id == "3FO3XO0QPN1B"
        assert detail.community_name == "绿城"
        assert detail.name == "绿城3室2厅1厨2卫"
        assert detail.area_square_meters == 130.0
        assert detail.raw_snapshot_url is None

    def test_fetches_via_api_when_not_cached(self) -> None:
        """When plan is not cached, searches the API by plan_id as keyword."""
        call_count = 0

        def handler(request: httpx.Request) -> httpx.Response:
            nonlocal call_count
            call_count += 1
            params = _extract_params(request)
            assert params["keyword"] == "PLAN-XYZ"
            return _ok_response(
                [
                    {
                        "planId": "PLAN-XYZ",
                        "commName": "某小区",
                        "name": "某户型",
                        "specsInfo": "2室",
                        "buildAreaFloat": 80.0,
                        "cityName": "上海",
                    }
                ]
            )

        client = httpx.Client(transport=httpx.MockTransport(handler))
        adapter = RealKujialeAdapter(
            app_key=APP_KEY, app_secret=APP_SECRET, client=client
        )

        detail = adapter.get_floorplan("PLAN-XYZ")

        assert call_count == 1
        assert detail.plan_id == "PLAN-XYZ"
        assert detail.city == "上海"

    def test_raises_key_error_when_not_found(self) -> None:
        """Raises KeyError when plan_id is not in cache and API returns no match."""

        def handler(_: httpx.Request) -> httpx.Response:
            return _ok_response([])

        client = httpx.Client(transport=httpx.MockTransport(handler))
        adapter = RealKujialeAdapter(
            app_key=APP_KEY, app_secret=APP_SECRET, client=client
        )

        with pytest.raises(KeyError):
            adapter.get_floorplan("nonexistent-plan")


# ------------------------------------------------------------------
# get_structure_mesh
# ------------------------------------------------------------------


class TestGetStructureMesh:
    def test_maps_structure_infos_to_mesh(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            params = _extract_params(request)
            assert params["plan_id"] == "PLAN-001"
            assert "/v2/floorplanstructure/data" in str(request.url)
            return _ok_response(STRUCTURE_INFOS_RESPONSE)

        client = httpx.Client(transport=httpx.MockTransport(handler))
        adapter = RealKujialeAdapter(
            app_key=APP_KEY, app_secret=APP_SECRET, client=client
        )

        mesh = adapter.get_structure_mesh("PLAN-001")

        assert mesh.plan_id == "PLAN-001"
        assert len(mesh.roomInfoList) == 2
        assert mesh.roomInfoList[0]["roomId"] == "843"
        assert mesh.roomInfoList[0]["name"] == "客厅"
        assert mesh.roomInfoList[0]["roomType"] == "living_room"
        assert mesh.roomInfoList[0]["area"] == 35.84
        assert mesh.roomInfoList[0]["roomContour"] is not None
        # second room uses "name" field fallback instead of "roomName"
        assert mesh.roomInfoList[1]["roomId"] == "844"
        assert mesh.roomInfoList[1]["name"] == "主卧"
        assert mesh.roomInfoList[1]["roomContour"] is None

        assert len(mesh.wallProfile) == 1
        assert mesh.wallProfile[0]["tp"] == "wall"

        # door + window + opening = 3 openings
        assert len(mesh.holeInfoList) == 3

        # pillar goes into elements
        assert len(mesh.elementMeshInfoList) == 1
        assert mesh.elementMeshInfoList[0]["tp"] == "pillar"

        assert mesh.raw_snapshot_url is None

    def test_normalizes_opening_variants_and_preserves_source_semantics(
        self,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        payload = json.loads(OPENING_VARIANTS_FIXTURE.read_text(encoding="utf-8"))

        def handler(_: httpx.Request) -> httpx.Response:
            return _ok_response(payload)

        client = httpx.Client(transport=httpx.MockTransport(handler))
        adapter = RealKujialeAdapter(
            app_key=APP_KEY,
            app_secret=APP_SECRET,
            client=client,
        )

        with caplog.at_level("INFO", logger="app.observability"):
            mesh = adapter.get_structure_mesh("PLAN-OPENING-VARIANTS")

        openings = {item["id"]: item for item in mesh.holeInfoList}
        assert set(openings) == {
            "floor-window",
            "bay-window",
            "sliding-door",
            "normal-window",
            "plain-opening",
        }
        assert openings["floor-window"] == {
            **next(
                item
                for item in payload["structureInfos"]
                if item.get("id") == "floor-window"
            ),
            "tp": "window",
            "opening_kind": "window",
            "opening_subtype": "FloorWindow",
            "raw_type": "FloorWindow",
            "host_ids": ["wall-bottom"],
            "plan_span": [
                {"x": 500.0, "y": 0.0},
                {"x": 1700.0, "y": 0.0},
            ],
            "sill_mm": 0.0,
            "head_mm": 2300.0,
        }
        assert openings["bay-window"]["opening_kind"] == "window"
        assert openings["bay-window"]["opening_subtype"] == "BayWindow"
        assert openings["bay-window"]["host_ids"] == ["wall-bottom"]
        assert (openings["bay-window"]["sill_mm"], openings["bay-window"]["head_mm"]) == (
            700.0,
            2100.0,
        )
        assert openings["sliding-door"]["opening_kind"] == "door"
        assert openings["sliding-door"]["opening_subtype"] == "SlidingDoor"
        assert openings["sliding-door"]["host_ids"] == ["wall-right"]
        assert openings["normal-window"]["raw_type"] == "Window"
        assert openings["plain-opening"]["opening_kind"] == "opening"
        assert len(mesh.roomInfoList) == 1
        assert len(mesh.wallProfile) == 6
        assert [
            item["id"] for item in mesh.elementMeshInfoList
        ] == ["unknown-opening-like-element"]
        assert "kujiale.structure.unknown_type" in caplog.text
        assert "PocketPortal" in caplog.text

    def test_handles_empty_structure_infos(self) -> None:
        def handler(_: httpx.Request) -> httpx.Response:
            return _ok_response({"structureInfos": []})

        client = httpx.Client(transport=httpx.MockTransport(handler))
        adapter = RealKujialeAdapter(
            app_key=APP_KEY, app_secret=APP_SECRET, client=client
        )

        mesh = adapter.get_structure_mesh("PLAN-EMPTY")

        assert mesh.plan_id == "PLAN-EMPTY"
        assert mesh.roomInfoList == []
        assert mesh.wallProfile == []
        assert mesh.holeInfoList == []
        assert mesh.elementMeshInfoList == []

    def test_handles_missing_structure_infos_key(self) -> None:
        def handler(_: httpx.Request) -> httpx.Response:
            return _ok_response({})

        client = httpx.Client(transport=httpx.MockTransport(handler))
        adapter = RealKujialeAdapter(
            app_key=APP_KEY, app_secret=APP_SECRET, client=client
        )

        mesh = adapter.get_structure_mesh("PLAN-NO-KEY")

        assert mesh.plan_id == "PLAN-NO-KEY"
        assert mesh.roomInfoList == []

    def test_api_error_raises_kujiale_api_error(self) -> None:
        def handler(_: httpx.Request) -> httpx.Response:
            return _error_response("2001", "无权限")

        client = httpx.Client(transport=httpx.MockTransport(handler))
        adapter = RealKujialeAdapter(
            app_key=APP_KEY, app_secret=APP_SECRET, client=client
        )

        with pytest.raises(KujialeApiError) as exc_info:
            adapter.get_structure_mesh("PLAN-NO-PERM")
        assert exc_info.value.code == "2001"

    def test_room_name_defaults_to_unnamed(self) -> None:
        """Room with no roomName and no name gets default '未命名空间'."""

        def handler(_: httpx.Request) -> httpx.Response:
            return _ok_response(
                {
                    "structureInfos": [
                        {"tp": "room", "id": "R1", "area": 10.0},
                    ]
                }
            )

        client = httpx.Client(transport=httpx.MockTransport(handler))
        adapter = RealKujialeAdapter(
            app_key=APP_KEY, app_secret=APP_SECRET, client=client
        )

        mesh = adapter.get_structure_mesh("PLAN-UNNAMED")

        assert mesh.roomInfoList[0]["name"] == "未命名空间"
        assert mesh.roomInfoList[0]["roomType"] == "unknown"


# ------------------------------------------------------------------
# from_settings factory
# ------------------------------------------------------------------


class TestFromSettings:
    def test_creates_adapter_from_settings_object(self) -> None:
        class FakeSettings:
            kujiale_app_key = "key-from-settings"
            kujiale_app_secret = "secret-from-settings"

        adapter = RealKujialeAdapter.from_settings(FakeSettings())

        assert adapter._app_key == "key-from-settings"
        assert adapter._app_secret == "secret-from-settings"


@pytest.mark.parametrize("fail", [False, True])
def test_owned_http_client_is_closed_even_on_request_error(monkeypatch, fail):
    created = []
    original = httpx.Client
    def handler(request):
        if fail:
            raise httpx.ReadTimeout("测试超时")
        return _ok_response([])
    def factory(**kwargs):
        client = original(transport=httpx.MockTransport(handler), **kwargs)
        created.append(client)
        return client
    monkeypatch.setattr(httpx, "Client", factory)
    adapter = RealKujialeAdapter(app_key=APP_KEY, app_secret=APP_SECRET)
    if fail:
        with pytest.raises(httpx.ReadTimeout):
            adapter.search_floorplans(keyword="测试")
    else:
        adapter.search_floorplans(keyword="测试")
    assert len(created) == 1 and created[0].is_closed


def test_injected_http_client_remains_caller_owned():
    with httpx.Client(transport=httpx.MockTransport(lambda _: _ok_response([]))) as client:
        adapter = RealKujialeAdapter(app_key=APP_KEY, app_secret=APP_SECRET, client=client)
        adapter.search_floorplans(keyword="测试")
        assert not client.is_closed
