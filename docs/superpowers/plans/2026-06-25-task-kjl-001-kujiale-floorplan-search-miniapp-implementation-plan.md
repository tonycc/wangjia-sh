# Kujiale Floorplan Search Miniapp Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 在微信小程序端实现“选择省份和城市 -> 输入小区名称搜索户型图 -> 选择具体户型图开始 AI 设计”的真实酷家乐闭环。

**Architecture:** 小程序只调用本项目 FastAPI，不直接访问酷家乐，也不持有 `appkey`/`appsecret`。后端新增真实 `KujialeAdapter`，统一封装酷家乐鉴权、区域 ID、社区搜索、多图户型搜索、户型详情/结构化 Mesh 获取，并继续向小程序暴露稳定的 `/api/v1/floorplans/*` 业务接口。

**Tech Stack:** FastAPI、Pydantic、SQLAlchemy、httpx、pytest、OpenAPI、openapi-typescript、微信小程序 TypeScript。

---

## 状态

状态: 未开始

## 官方接口依据

- 酷家乐概述文档：`https://open.kujiale.com/pub/saas/open-platform/doc-detail?app_id=21&nav_id=3&tree_tab=a&doc_tab=doc&node_id=3732&node_type=1`
- 酷家乐开发指南：所有开放 API 额外追加 `appkey`、`timestamp`、`sign`；无 `appuid` 时 `sign = md5(appsecret + appkey + timestamp)`。
- 区域 ID 附件：`https://qhstatic-cos.kujiale.com/openapi/cities.json` 或文档中新版附件 `https://qhstaticssl.kujiale.com/application/json/1747202252338/61C6FC156D73E4E58178DEEF5590076D.json`
- 小区模糊搜索：`GET https://openapi.kujiale.com/v2/community/search`
  - 必填：`keyword`、`area_id`
  - 可选：`locale`
  - 返回最多 30 条，关键字段：`stateId/stateName/cityId/cityName/regionId/regionName/obsCommunityId/commName`
- 多图户型搜索：`GET https://openapi.kujiale.com/v2/floorplan/image/search`
  - 必填：`keyword`
  - 可选：`area_id`、`spec_type`、`area_type`、`start`、`num`、`locale`、`public_type`、`project_type`、`precise`
  - 关键返回：`planId`、`communityId`、`commName`、`name`、`specsInfo`、`buildAreaFloat`、`srcAreaFloat`、`imageUrl`、`withoutDimensionLine`、`wallCenterLine`、`insideTheWall`、`png`
- 户型详情/结构后续仍沿用当前链路需要的接口：
  - `输出户型结构化Mesh信息`
  - `获取方案户型各层房间、墙体等数据`
  - 若选择的接口仅限商家体系内户型，需要在真实联调阶段确认酷家乐搜索返回的公共户型是否可直接获取 Mesh；不可直接获取时需先走官方“户型获取（异步）/导入”能力再生成设计所需快照。

## 现状与边界

- 当前小程序 [apps/wechat-miniapp/miniprogram/pages/plan-search/index.ts](../../apps/wechat-miniapp/miniprogram/pages/plan-search/index.ts) 只传 `city`、`community` 给 `searchFloorplans`，并用本地静态图替代真实缩略图。
- 当前后端 [apps/api/app/domains/floorplans/router.py](../../apps/api/app/domains/floorplans/router.py) 在 `kujiale_mode == "mock"` 时返回 `MockKujialeAdapter`，`real` 模式直接 `501`。
- 当前 adapter 协议 [apps/api/app/integrations/kujiale/base.py](../../apps/api/app/integrations/kujiale/base.py) 已包含 `search_floorplans`、`get_floorplan`、`get_structure_mesh`，可在此基础上扩展真实实现。
- 本方案会修改 API 契约，必须同步导出 OpenAPI、生成 `packages/api-client`，并运行小程序 typecheck。
- 本方案不在小程序中展示酷家乐品牌、接口路径、`AppKey`、`planId` 等技术信息；`plan_id` 仅作为内部业务标识存储和传递。

## 对外业务接口设计

### 1. 区域列表

新增：

```http
GET /api/v1/floorplans/areas
```

响应：

```json
{
  "provinces": [
    {
      "id": 11,
      "name": "浙江省",
      "cities": [
        { "id": 175, "name": "杭州市" }
      ]
    }
  ]
}
```

说明：后端从酷家乐区域附件读取并缓存省/市数据。小程序只展示省市两级，后续区县不作为首版选择项。

### 2. 小区搜索

新增：

```http
GET /api/v1/floorplans/communities/search?area_id=175&keyword=绿城
```

响应：

```json
[
  {
    "community_id": "3FO4K4VY0L1D",
    "name": "绿园",
    "province_id": 11,
    "province_name": "浙江省",
    "city_id": 175,
    "city_name": "杭州市",
    "region_id": 2146,
    "region_name": "西湖区"
  }
]
```

说明：后端调用酷家乐 `/v2/community/search`，限制 `keyword` 最少 2 个字符，错误时返回业务友好的 502/503。

### 3. 户型图搜索

扩展现有：

```http
GET /api/v1/floorplans/search?area_id=175&community_id=3FO4K4VY0L1D&community=绿园&spec_type=3&area_type=4&start=0&num=20
```

响应保持兼容 `FloorPlanSearchResult[]`，并新增可选字段：

```json
[
  {
    "plan_id": "3FO4K4W0BJC4",
    "city": "杭州市",
    "community_name": "良渚文化村・阳光天际",
    "name": "良渚文化村・阳光天际1室1厅1厨1卫",
    "area_square_meters": 135,
    "room_summary": "1室1厅1卫1厨",
    "thumbnail_url": "https://fphimage-cos.kujiale.com/fph/20210610/479a7a9d47740034.png",
    "community_id": "3FO4K4ESO1TE",
    "province": "浙江省",
    "source": "kujiale"
  }
]
```

说明：首版仍返回数组以减少前端改动；分页信息后续如需“加载更多”，再升级为 `{ total, start, num, items }` 包装结构。

### 4. 选择户型并开始 AI 设计

沿用当前链路：

```http
POST /api/v1/floorplans/{plan_id}/snapshots
POST /api/v1/floorplans/{plan_id}/colored-preview
POST /api/v1/render-jobs
```

说明：小程序选择户型后保存 `FloorPlanSearchResult`，进入户型确认/风格选择/布局确认；后端在创建快照时通过真实 adapter 拉取户型详情和 Mesh，并持久化到现有 `floor_plan_snapshots`、`structure_snapshots`。

## 文件职责

- Create: `apps/api/app/integrations/kujiale/client.py`  
  酷家乐 HTTP 客户端，负责签名、超时、统一响应解析、错误映射。
- Create: `apps/api/app/integrations/kujiale/real.py`  
  真实 adapter，实现 `search_communities`、`search_floorplans`、`get_floorplan`、`get_structure_mesh`。
- Create: `apps/api/app/integrations/kujiale/areas.py`  
  区域附件读取、归一化和 TTL 缓存。
- Modify: `apps/api/app/integrations/kujiale/base.py`  
  扩展协议，兼容真实社区搜索和区域列表。
- Modify: `apps/api/app/integrations/kujiale/schemas.py`  
  增加区域、小区、真实户型搜索响应中间模型。
- Modify: `apps/api/app/domains/floorplans/schemas.py`  
  增加小程序业务响应 schema。
- Modify: `apps/api/app/domains/floorplans/service.py`  
  增加区域列表、小区搜索和真实户型字段映射。
- Modify: `apps/api/app/domains/floorplans/router.py`  
  新增区域/小区接口，`real` 模式接入真实 adapter。
- Modify: `apps/api/app/core/config.py`、`apps/api/app/core/runtime_config.py`、`apps/api/app/domains/admin/*`  
  增加 `kujiale_base_url`、`kujiale_area_catalog_url`、请求超时等可配置项。
- Modify: `apps/wechat-miniapp/miniprogram/services/api.ts`  
  增加区域、小区搜索 API 类型封装，扩展户型搜索查询参数。
- Modify: `apps/wechat-miniapp/miniprogram/pages/plan-search/*`  
  改造成省市选择、小区搜索建议、户型结果列表，并展示真实缩略图。
- Generated: `packages/api-client/openapi.json`、`packages/api-client/src/generated/schema.d.ts`  
  只通过导出和生成脚本更新。

## Task 1: 后端酷家乐鉴权客户端

**Files:**
- Create: `apps/api/app/integrations/kujiale/client.py`
- Test: `apps/api/tests/integrations/test_kujiale_client.py`

- [ ] **Step 1: 编写签名测试**

```python
from app.integrations.kujiale.client import build_kujiale_signature


def test_build_kujiale_signature_without_appuid() -> None:
    assert build_kujiale_signature(
        app_secret="secret",
        app_key="appkey1234",
        timestamp=1485878400000,
    ) == "88a413d6685b55f14f3bc659ddd00001"
```

该期望值来自 `md5("secretappkey12341485878400000")`。

- [ ] **Step 2: 编写统一响应解析测试**

```python
import pytest

from app.integrations.kujiale.client import KujialeApiError, parse_kujiale_response


def test_parse_kujiale_response_returns_d_on_success() -> None:
    assert parse_kujiale_response({"c": "0", "m": "", "d": {"ok": True}}) == {"ok": True}


def test_parse_kujiale_response_raises_on_business_error() -> None:
    with pytest.raises(KujialeApiError) as exc_info:
        parse_kujiale_response({"c": "-1", "m": "invalid", "d": None})
    assert exc_info.value.code == "-1"
    assert "invalid" in str(exc_info.value)
```

- [ ] **Step 3: 实现客户端**

```python
import hashlib
from typing import Any


class KujialeApiError(Exception):
    def __init__(self, code: str, message: str) -> None:
        self.code = code
        super().__init__(message or f"酷家乐接口返回异常: {code}")


def build_kujiale_signature(
    *,
    app_secret: str,
    app_key: str,
    timestamp: int,
    appuid: str | None = None,
) -> str:
    raw = f"{app_secret}{app_key}{appuid or ''}{timestamp}"
    return hashlib.md5(raw.encode("utf-8")).hexdigest()


def parse_kujiale_response(payload: dict[str, Any]) -> Any:
    code = str(payload.get("c", ""))
    if code != "0":
        raise KujialeApiError(code=code, message=str(payload.get("m") or ""))
    return payload.get("d")
```

- [ ] **Step 4: 运行测试**

```sh
cd apps/api && uv run pytest tests/integrations/test_kujiale_client.py -q
```

Expected: 新增测试全部通过。

## Task 2: 区域数据和小区搜索

**Files:**
- Create: `apps/api/app/integrations/kujiale/areas.py`
- Modify: `apps/api/app/integrations/kujiale/base.py`
- Modify: `apps/api/app/integrations/kujiale/schemas.py`
- Modify: `apps/api/app/domains/floorplans/schemas.py`
- Modify: `apps/api/app/domains/floorplans/service.py`
- Modify: `apps/api/app/domains/floorplans/router.py`
- Test: `apps/api/tests/domains/test_floorplan_service.py`
- Test: `apps/api/tests/api/test_floorplan_routes.py`

- [ ] **Step 1: 增加业务 schema**

```python
class FloorPlanCity(BaseModel):
    id: int
    name: str


class FloorPlanProvince(BaseModel):
    id: int
    name: str
    cities: list[FloorPlanCity] = Field(default_factory=list)


class FloorPlanAreaCatalog(BaseModel):
    provinces: list[FloorPlanProvince] = Field(default_factory=list)


class FloorPlanCommunitySearchResult(BaseModel):
    community_id: str
    name: str
    province_id: int | None = None
    province_name: str | None = None
    city_id: int
    city_name: str
    region_id: int | None = None
    region_name: str | None = None
```

- [ ] **Step 2: 新增路由**

```python
@router.get("/api/v1/floorplans/areas", response_model=FloorPlanAreaCatalog)
def list_floorplan_areas(
    service: Annotated[FloorPlanService, Depends(get_floorplan_service)],
) -> FloorPlanAreaCatalog:
    return service.list_areas()


@router.get(
    "/api/v1/floorplans/communities/search",
    response_model=list[FloorPlanCommunitySearchResult],
)
def search_floorplan_communities(
    area_id: Annotated[int, Query(gt=0)],
    keyword: Annotated[str, Query(min_length=2)],
    service: Annotated[FloorPlanService, Depends(get_floorplan_service)],
) -> list[FloorPlanCommunitySearchResult]:
    return service.search_communities(area_id=area_id, keyword=keyword)
```

- [ ] **Step 3: mock adapter 保持可测**

Mock 返回至少两个省市和 “阳光花园” 小区，确保本地不配置真实密钥也能跑通小程序。

- [ ] **Step 4: 路由测试**

```python
def test_list_floorplan_areas_route_returns_mock_catalog(client: TestClient) -> None:
    response = client.get("/api/v1/floorplans/areas")
    assert response.status_code == 200
    assert response.json()["provinces"]


def test_search_floorplan_communities_route_returns_results(client: TestClient) -> None:
    response = client.get(
        "/api/v1/floorplans/communities/search",
        params={"area_id": 440300, "keyword": "阳光"},
    )
    assert response.status_code == 200
    assert response.json()[0]["community_id"]
```

- [ ] **Step 5: 运行测试**

```sh
cd apps/api && uv run pytest tests/api/test_floorplan_routes.py tests/domains/test_floorplan_service.py -q
```

Expected: 受影响 floorplan 测试通过。

## Task 3: 真实多图户型搜索 adapter

**Files:**
- Create: `apps/api/app/integrations/kujiale/real.py`
- Modify: `apps/api/app/domains/floorplans/router.py`
- Modify: `apps/api/app/domains/floorplans/schemas.py`
- Modify: `apps/api/app/domains/floorplans/service.py`
- Test: `apps/api/tests/integrations/test_kujiale_real_adapter.py`

- [ ] **Step 1: 扩展 `FloorPlanSearchResult`**

```python
class FloorPlanSearchResult(BaseModel):
    plan_id: str
    city: str
    community_name: str
    name: str
    area_square_meters: float
    room_summary: str
    thumbnail_url: str | None = None
    community_id: str | None = None
    province: str | None = None
    source: str = "kujiale"
```

- [ ] **Step 2: 扩展路由查询参数**

`/api/v1/floorplans/search` 保留旧 `city/community/keyword`，新增 `area_id/community_id/spec_type/area_type/start/num`。当 `community_id` 存在时，以真实搜索参数为准；旧参数继续支持 mock 和兼容调用。

- [ ] **Step 3: 实现真实搜索字段映射**

```python
return KujialeFloorPlan(
    plan_id=item["planId"],
    city=item.get("cityName") or "",
    community_name=item.get("commName") or "",
    name=item.get("name") or item.get("commName") or "未命名户型",
    area_square_meters=float(item.get("buildAreaFloat") or item.get("srcAreaFloat") or 0),
    room_summary=item.get("specsInfo") or "",
    thumbnail_url=(
        item.get("png")
        or item.get("withoutDimensionLine")
        or item.get("imageUrl")
    ),
    community_id=item.get("communityId"),
    province=item.get("stateName"),
)
```

- [ ] **Step 4: `real` 模式返回真实 adapter**

```python
cfg = get_effective_config(db_session)
if cfg.kujiale_mode == "mock":
    return MockKujialeAdapter()
if cfg.kujiale_mode == "real":
    if not cfg.kujiale_app_key or not cfg.kujiale_app_secret:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="酷家乐服务未配置")
    return RealKujialeAdapter.from_settings(cfg)
```

- [ ] **Step 5: httpx MockTransport 测试**

测试真实 adapter 调用 `/v2/community/search` 与 `/v2/floorplan/image/search` 时会追加 `appkey/timestamp/sign`，并能把 `planId/specsInfo/png` 映射成内部模型。

- [ ] **Step 6: 运行测试**

```sh
cd apps/api && uv run pytest tests/integrations/test_kujiale_real_adapter.py tests/api/test_floorplan_routes.py -q
```

Expected: 新增真实 adapter 测试和现有路由测试通过。

## Task 4: 选择户型后的快照和 Mesh 闭环

**Files:**
- Modify: `apps/api/app/integrations/kujiale/real.py`
- Modify: `apps/api/app/domains/floorplans/service.py`
- Test: `apps/api/tests/domains/test_floorplan_service.py`
- Test: `apps/api/tests/workers/test_render_pipeline.py`

- [ ] **Step 1: 明确真实 `get_floorplan(plan_id)` 策略**

首版直接复用搜索结果可用字段，并在 `RealKujialeAdapter` 内维护短 TTL 查询缓存，缓存键为 `plan_id`。如果缓存不存在，则通过酷家乐可用的户型详情/图片接口回源；回源接口必须在实现时以官方对应文档为准。

- [ ] **Step 2: 明确真实 `get_structure_mesh(plan_id)` 策略**

优先调用“输出户型结构化Mesh信息（oauth）”或“输出户型结构化Mesh信息”接口，将结果映射到当前 `KujialeStructureMesh.roomInfoList/wallProfile/holeInfoList/elementMeshInfoList`。如果酷家乐返回权限错误，后端返回 502，并记录 `floorplan.kujiale.mesh_permission_denied` 日志。

- [ ] **Step 3: 保持渲染链路兼容**

`FloorPlanService.create_snapshots()` 仍写入 `floor_plan_snapshots` 和 `structure_snapshots`，不新增数据库表。真实原始响应继续通过 `storage.put_json("kujiale/floorplans/{plan_id}/raw.json", ...)` 保存。

- [ ] **Step 4: 增加失败测试**

```python
def test_create_snapshots_rolls_back_when_real_mesh_missing(db_session: Session) -> None:
    service = FloorPlanService(db_session=db_session, adapter=AdapterThatRaisesOnMesh())
    with pytest.raises(FloorPlanNotFoundError):
        service.create_snapshots("missing")
```

- [ ] **Step 5: 运行测试**

```sh
cd apps/api && uv run pytest tests/domains/test_floorplan_service.py tests/workers/test_render_pipeline.py -q
```

Expected: 快照、渲染任务创建、worker 管线测试通过。

## Task 5: OpenAPI 和生成类型

**Files:**
- Modify by script: `packages/api-client/openapi.json`
- Modify by script: `packages/api-client/src/generated/schema.d.ts`
- Test: `packages/shared-contracts`、`packages/api-client`

- [ ] **Step 1: 导出 OpenAPI**

```sh
cd apps/api && uv run python scripts/export_openapi.py
```

Expected: `packages/api-client/openapi.json` 包含 `/api/v1/floorplans/areas`、`/api/v1/floorplans/communities/search` 和扩展后的 `/api/v1/floorplans/search` 参数。

- [ ] **Step 2: 生成 API client 类型**

```sh
npm --workspace packages/api-client run generate
```

Expected: `packages/api-client/src/generated/schema.d.ts` 更新，不手工修改生成文件。

- [ ] **Step 3: 契约验证**

```sh
npm run check:openapi-drift
npm --workspace packages/api-client run typecheck
npm --workspace packages/shared-contracts run typecheck
```

Expected: 全部通过。

## Task 6: 小程序 API 封装

**Files:**
- Modify: `apps/wechat-miniapp/miniprogram/services/api.ts`

- [ ] **Step 1: 增加类型导出**

```ts
export type FloorPlanAreaCatalog =
  paths["/api/v1/floorplans/areas"]["get"]["responses"][200]["content"]["application/json"];
export type FloorPlanCommunitySearchResult =
  paths["/api/v1/floorplans/communities/search"]["get"]["responses"][200]["content"]["application/json"][number];
```

- [ ] **Step 2: 增加请求封装**

```ts
export function listFloorplanAreas(): Promise<FloorPlanAreaCatalog> {
  return request<FloorPlanAreaCatalog>({
    method: "GET",
    path: "/api/v1/floorplans/areas",
  });
}

export function searchFloorplanCommunities(query: {
  area_id: number;
  keyword: string;
}): Promise<FloorPlanCommunitySearchResult[]> {
  return request<FloorPlanCommunitySearchResult[]>({
    method: "GET",
    path: "/api/v1/floorplans/communities/search",
    query,
  });
}
```

- [ ] **Step 3: 保持 `searchFloorplans` 兼容**

继续使用生成类型 `FloorPlanSearchQuery`，调用方改传 `area_id/community_id/spec_type/area_type/start/num`。

## Task 7: 小程序选择省市和小区搜索交互

**Files:**
- Modify: `apps/wechat-miniapp/miniprogram/pages/plan-search/index.ts`
- Modify: `apps/wechat-miniapp/miniprogram/pages/plan-search/index.wxml`
- Modify: `apps/wechat-miniapp/miniprogram/pages/plan-search/index.wxss`

- [ ] **Step 1: 页面状态调整**

新增状态：

```ts
provinces: [] as FloorPlanAreaCatalog["provinces"],
selectedProvinceId: 0,
selectedCityId: 0,
selectedCityName: "",
communityKeyword: "",
communityOptions: [] as FloorPlanCommunitySearchResult[],
selectedCommunityId: "",
communitySearchLoading: false,
```

- [ ] **Step 2: 加载区域**

`onLoad()` 先 `listFloorplanAreas()`，默认选择第一个省市；失败时展示“城市列表加载失败，请稍后重试”。

- [ ] **Step 3: 省市选择 UI**

首版使用两个 picker：省份 picker 选择后重置城市；城市 picker 选择后清空小区和户型结果。

- [ ] **Step 4: 小区搜索**

输入小区名后，点击搜索或输入框 blur 时调用 `searchFloorplanCommunities({ area_id: selectedCityId, keyword: communityKeyword })`。少于 2 个字符时提示“请输入至少 2 个字的小区名”。

- [ ] **Step 5: 小区选择后搜索户型**

用户点选小区建议后调用：

```ts
await searchFloorplans({
  area_id: selectedCityId,
  community_id: selectedCommunityId,
  community: selectedCommunity.name,
  spec_type: toSpecType(this.data.selectedRoom),
  area_type: toAreaType(this.data.selectedAreaRange),
  start: 0,
  num: 20,
});
```

- [ ] **Step 6: 展示真实户型图**

`toPlanViews()` 改为优先使用 `plan.thumbnail_url`，没有时再使用本地 fallback 图。

```ts
floorplanImage: plan.thumbnail_url || FLOORPLAN_IMAGES[index % FLOORPLAN_IMAGES.length],
```

- [ ] **Step 7: 选择户型后保持当前后续流程**

`handleNext()` 继续 `saveSelectedPlan(plan)` 并进入 `/pages/floorplan-confirm/index`，不在小程序展示 `plan_id`。

## Task 8: 验证与验收

**Files:**
- No direct source change unless previous tasks expose issues.

- [ ] **Step 1: 后端验证**

```sh
cd apps/api && uv run pytest tests/api/test_floorplan_routes.py tests/domains/test_floorplan_service.py tests/integrations/test_kujiale_client.py tests/integrations/test_kujiale_real_adapter.py -q
cd apps/api && uv run ruff check .
```

Expected: 全部通过。

- [ ] **Step 2: 契约和小程序验证**

```sh
npm run check:openapi-drift
npm run typecheck:wechat
npm run lint:wechat
```

Expected: 全部通过。

- [ ] **Step 3: 本地联调**

```sh
npm run start:local
```

验收路径：

1. 管理端配置 `kujiale_mode=mock` 时，小程序仍可用样本数据完成选户型。
2. 管理端配置 `kujiale_mode=real` 且写入真实 AppKey/AppSecret 后，小程序可加载省市。
3. 选择省市后输入小区名，返回最多 30 条小区建议。
4. 选择小区后展示真实户型列表、户型名、面积、房室厅卫和真实缩略图。
5. 选择户型后进入户型确认，并能继续风格选择、布局确认和创建 AI 渲染任务。

## 风险和处理策略

- 酷家乐公共户型搜索结果不一定允许直接获取 Mesh。若真实联调返回权限错误，本任务只完成搜索与选型 UI，后续拆分“户型导入/异步获取”任务。
- 酷家乐户型图片 URL 可能有防盗链或有效期限制。小程序先直接展示；若真机无法加载，后端增加图片代理或对象存储转存。
- 区域附件地址可能变更。配置 `kujiale_area_catalog_url`，默认使用官方当前附件；失败时保留上一次缓存，冷启动失败返回 503。
- 搜索接口返回量较大。首版 `num=20`，不做无限加载；后续根据产品需要扩展分页包装响应。

## 自检

- [x] 覆盖用户要求的 1、省份城市选择；2、小区名称搜索户型图；3、选择户型图开始 AI 设计。
- [x] 覆盖官方鉴权、区域附件、小区模糊搜索、多图户型搜索。
- [x] 覆盖后端、小程序、OpenAPI 生成、测试和验收。
- [x] 未要求手工修改生成产物。
- [x] 未把酷家乐密钥放到小程序端。
