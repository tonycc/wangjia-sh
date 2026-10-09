"""Real Kujiale adapter -- calls the Kujiale Open API over HTTPS."""

from __future__ import annotations

import time

import httpx

from app.core.logging import log_event
from app.domains.floorplans.openings import (
    normalize_opening_kind,
    normalize_opening_payload,
    opening_raw_type,
)
from app.domains.floorplans.schemas import (
    FloorPlanAreaCatalog,
    FloorPlanCity,
    FloorPlanCommunitySearchResult,
    FloorPlanProvince,
)
from app.integrations.kujiale.client import (
    build_kujiale_signature,
    parse_kujiale_response,
)
from app.integrations.kujiale.schemas import (
    KujialeFloorPlan,
    KujialeFloorPlanDetail,
    KujialeFloorPlanSearchPage,
    KujialeStructureMesh,
)


class RealKujialeAdapter:
    BASE_URL = "https://openapi.kujiale.com"
    AREA_CATALOG_URL = (
        "https://qhstaticssl.kujiale.com/application/json/"
        "1747202252338/61C6FC156D73E4E58178DEEF5590076D.json"
    )

    def __init__(
        self,
        *,
        app_key: str,
        app_secret: str,
        appuid: str | None = None,
        client: httpx.Client | None = None,
    ) -> None:
        self._app_key = app_key
        self._app_secret = app_secret
        self._appuid = appuid
        self._client = client
        self._plan_cache: dict[str, KujialeFloorPlan] = {}

    def _request(self, method: str, url: str, **kwargs) -> httpx.Response:
        # 注入的客户端由调用方管理；自建连接在每次请求结束后确定性释放。
        if self._client is not None:
            return self._client.request(method, url, **kwargs)
        with httpx.Client(timeout=15) as client:
            return client.request(method, url, **kwargs)

    @classmethod
    def from_settings(cls, settings: object) -> RealKujialeAdapter:
        return cls(
            app_key=settings.kujiale_app_key,  # type: ignore[attr-defined]
            app_secret=settings.kujiale_app_secret,  # type: ignore[attr-defined]
            appuid=getattr(settings, "kujiale_appuid", None),
        )

    # ------------------------------------------------------------------
    # Auth helpers
    # ------------------------------------------------------------------

    def _auth_params(self, *, appuid: str | None = None) -> dict[str, str]:
        ts = int(time.time() * 1000)
        sign = build_kujiale_signature(
            app_secret=self._app_secret,
            app_key=self._app_key,
            timestamp=ts,
            appuid=appuid,
        )
        params: dict[str, str] = {
            "appkey": self._app_key,
            "timestamp": str(ts),
            "sign": sign,
        }
        if appuid:
            params["appuid"] = appuid
        return params

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def list_areas(self) -> FloorPlanAreaCatalog:
        resp = self._request("GET", self.AREA_CATALOG_URL)
        resp.raise_for_status()
        raw_provinces = resp.json()
        provinces: list[FloorPlanProvince] = []
        for prov in raw_provinces:
            cities = [
                FloorPlanCity(id=city["areaId"], name=city["name"])
                for city in prov.get("childAreas", [])
            ]
            provinces.append(
                FloorPlanProvince(
                    id=prov["areaId"],
                    name=prov["name"],
                    cities=cities,
                )
            )
        return FloorPlanAreaCatalog(provinces=provinces)

    def search_communities(
        self, area_id: int, keyword: str
    ) -> list[FloorPlanCommunitySearchResult]:
        params = {**self._auth_params(), "area_id": str(area_id), "keyword": keyword}
        resp = self._request("GET",
            f"{self.BASE_URL}/v2/community/search", params=params
        )
        resp.raise_for_status()
        d = parse_kujiale_response(resp.json())
        if not d:
            return []
        items = d if isinstance(d, list) else d.get("list", d.get("data", []))
        if not items:
            return []
        return [
            FloorPlanCommunitySearchResult(
                community_id=item.get("obsCommunityId") or "",
                name=item.get("commName") or "",
                province_id=item.get("stateId"),
                province_name=item.get("stateName"),
                city_id=item.get("cityId") or 0,
                city_name=item.get("cityName") or "",
            )
            for item in items
        ]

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
        effective_keyword = keyword or community
        params: dict[str, str] = {
            **self._auth_params(),
            "start": str(start),
            "num": str(num),
        }
        if effective_keyword:
            params["keyword"] = effective_keyword
        if area_id is not None:
            params["area_id"] = str(area_id)
        if community_id:
            params["community_id"] = community_id
        if spec_type is not None:
            params["spec_type"] = str(spec_type)
        if area_type is not None:
            params["area_type"] = str(area_type)

        resp = self._request("GET",
            f"{self.BASE_URL}/v2/floorplan/image/search", params=params
        )
        resp.raise_for_status()
        d = parse_kujiale_response(resp.json())
        if not d:
            return KujialeFloorPlanSearchPage()
        if isinstance(d, list):
            items = d
            total = len(items)
        else:
            items = d.get("list", d.get("data", []))
            total_raw = d.get("total")
            total = int(total_raw) if total_raw is not None else len(items or [])
        if not items:
            return KujialeFloorPlanSearchPage(total=total)
        results = [self._map_floorplan(item) for item in items]
        for plan in results:
            self._plan_cache[plan.plan_id] = plan
        return KujialeFloorPlanSearchPage(items=results, total=total)

    def get_floorplan(self, plan_id: str) -> KujialeFloorPlanDetail:
        cached = self._plan_cache.get(plan_id)
        if cached:
            return KujialeFloorPlanDetail(
                plan_id=cached.plan_id,
                city=cached.city,
                community_name=cached.community_name,
                name=cached.name,
                area_square_meters=cached.area_square_meters,
                room_summary=cached.room_summary,
                thumbnail_url=cached.thumbnail_url,
                community_id=cached.community_id,
                province=cached.province,
            )
        # #12(OPT3-5)最后手段:进程内缓存未命中 → plan_id 当 keyword 搜 API 兜底填缓存(留痕)
        log_event("kujiale.get_floorplan.keyword_fallback", plan_id=plan_id)
        self.search_floorplans(keyword=plan_id)
        cached = self._plan_cache.get(plan_id)
        if cached:
            return KujialeFloorPlanDetail(
                plan_id=cached.plan_id,
                city=cached.city,
                community_name=cached.community_name,
                name=cached.name,
                area_square_meters=cached.area_square_meters,
                room_summary=cached.room_summary,
                thumbnail_url=cached.thumbnail_url,
                community_id=cached.community_id,
                province=cached.province,
            )
        raise KeyError(plan_id)

    def get_structure_mesh(self, plan_id: str) -> KujialeStructureMesh:
        params = {**self._auth_params(appuid=self._appuid), "plan_id": plan_id}
        resp = self._request("GET",
            f"{self.BASE_URL}/v2/floorplanstructure/data", params=params
        )
        resp.raise_for_status()
        data = parse_kujiale_response(resp.json())
        if not data or not isinstance(data, dict):
            return KujialeStructureMesh(plan_id=plan_id)

        infos = data.get("structureInfos", [])
        rooms: list[dict] = []
        walls: list[dict] = []
        openings: list[dict] = []
        elements: list[dict] = []

        for item in infos:
            if not isinstance(item, dict):
                continue
            raw_type = opening_raw_type(item) or ""
            normalized_type = raw_type.casefold()
            opening_kind = normalize_opening_kind(item)
            if normalized_type == "room":
                rooms.append(self._map_room(item))
            elif normalized_type == "wall":
                walls.append(item)
            elif opening_kind is not None:
                normalized = normalize_opening_payload(item)
                assert normalized is not None
                openings.append(normalized)
                if not normalized.get("plan_span"):
                    log_event(
                        "kujiale.structure.opening_geometry_missing",
                        plan_id=plan_id,
                        item_id=str(item.get("id") or ""),
                        raw_type=raw_type or "<missing>",
                    )
            else:
                elements.append(item)
                if normalized_type not in {
                    "beam",
                    "column",
                    "floorhole",
                    "pillar",
                }:
                    log_event(
                        "kujiale.structure.unknown_type",
                        plan_id=plan_id,
                        item_id=str(item.get("id") or ""),
                        raw_type=raw_type or "<missing>",
                        error_code="input_structure_type_unknown",
                    )

        return KujialeStructureMesh(
            plan_id=plan_id,
            roomInfoList=rooms,
            wallProfile=walls,
            holeInfoList=openings,
            elementMeshInfoList=elements,
        )

    @staticmethod
    def _map_room(item: dict) -> dict:
        name = item.get("roomName") or item.get("name") or "未命名空间"
        return {
            "roomId": item.get("id"),
            "name": name,
            "roomType": item.get("roomType", "unknown"),
            "area": item.get("area"),
            "roomContour": item.get("roomContour"),
        }

    def create_design(self, plan_id: str) -> str:
        if not self._appuid:
            raise RuntimeError("appuid is required for create_design")
        params = {**self._auth_params(appuid=self._appuid), "plan_id": plan_id}
        resp = self._request("POST",
            f"{self.BASE_URL}/v2/design/creation", params=params
        )
        resp.raise_for_status()
        design_id = parse_kujiale_response(resp.json())
        if not design_id or not isinstance(design_id, str):
            raise RuntimeError(f"create_design returned unexpected: {design_id}")
        return design_id

    # ------------------------------------------------------------------
    # Internal mapping
    # ------------------------------------------------------------------

    @staticmethod
    def _map_floorplan(item: dict) -> KujialeFloorPlan:
        return KujialeFloorPlan(
            plan_id=item["planId"],
            city=item.get("cityName") or "",
            community_name=item.get("commName") or "",
            name=item.get("name") or item.get("commName") or "未命名户型",
            area_square_meters=float(
                item.get("buildAreaFloat") or item.get("srcAreaFloat") or 0
            ),
            room_summary=item.get("specsInfo") or "",
            thumbnail_url=(
                item.get("png")
                or item.get("withoutDimensionLine")
                or item.get("imageUrl")
            ),
            community_id=item.get("communityId"),
            province=item.get("stateName"),
        )
