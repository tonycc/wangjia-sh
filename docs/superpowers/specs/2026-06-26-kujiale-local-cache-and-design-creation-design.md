# 酷家乐数据本地化缓存 + 生成方案集成

**状态：** 未实施；当前仍使用 `MockKujialeAdapter`，本文仅作为真实接入候选设计，实施前需按当前 API 契约重新评审。

## 背景

当前小程序户型搜索流程中，用户从公搜接口 (`/v2/floorplan/image/search`) 选择的户型无法直接获取矢量结构数据（rooms, walls, doors/windows），原因是公搜户型不属于当前账号，调用 `/v2/floorplanstructure/data` 会返回 "Owner check failed"。

同时，每次用户操作都实时调用酷家乐 API，存在以下问题：
- **配额浪费**：同一个小区/户型被多个用户反复搜索时重复调 API
- **响应慢**：每个接口调用 200-500ms，多接口串行更慢
- **不稳定**：依赖外部服务可用性

## 目标

1. 增加"生成方案"环节，使公搜户型也能获取矢量结构数据
2. 将酷家乐返回的小区、户型、结构数据持久化到本地数据库
3. 后续请求优先从本地获取，减少 API 调用

## 整体流程

```
用户选择省市 → 搜索小区 → 选择小区 → 浏览户型列表 → 选择户型 → 生成方案 → 获取结构数据 → 房间确认 → AI渲染
                  ↓              ↓               ↓            ↓              ↓
              存 community    存 floorplan     存 floorplan   存 design_id   存 structure
              到本地表         到本地表          详情到本地表    到 floorplan表  到本地表
```

### API 调用链路

| 步骤 | 酷家乐接口 | 入参 | 出参 | appuid | 本地缓存 |
|------|-----------|------|------|--------|---------|
| 搜索小区 | `/v2/community/search` | area_id, keyword | community 列表 | 不需要 | 存入 `kujiale_communities` |
| 搜索户型 | `/v2/floorplan/image/search` | keyword, area_id, community_id | floorplan 列表 | 不需要 | 存入 `kujiale_floorplans` |
| 生成方案 | `/v2/design/creation` | plan_id, appuid | design_id | 需要 | 回填到 `kujiale_floorplans.design_id` |
| 获取结构 | `/v2/floorplanstructure/data` | design_id, appuid | structureInfos | 需要 | 存入 `kujiale_structures` |

## 数据库设计

### 表 1: `kujiale_communities` — 小区

| 列名 | 类型 | 说明 |
|------|------|------|
| id | SERIAL PK | 自增主键 |
| community_id | VARCHAR(64) UNIQUE | 酷家乐小区 ID (obsCommunityId) |
| name | VARCHAR(128) | 小区名称 |
| province_id | INTEGER | 省份 area_id |
| province_name | VARCHAR(64) | 省份名称 |
| city_id | INTEGER | 城市 area_id |
| city_name | VARCHAR(64) | 城市名称 |
| region_id | INTEGER | 区县 area_id |
| region_name | VARCHAR(64) | 区县名称 |
| created_at | TIMESTAMPTZ | 创建时间 |
| updated_at | TIMESTAMPTZ | 更新时间 |

索引：`(city_id, name)` — 按城市搜索小区

### 表 2: `kujiale_floorplans` — 户型图

| 列名 | 类型 | 说明 |
|------|------|------|
| id | SERIAL PK | 自增主键 |
| plan_id | VARCHAR(64) UNIQUE | 酷家乐户型 planId |
| community_id | VARCHAR(64) FK | 所属小区 → `kujiale_communities.community_id` |
| name | VARCHAR(128) | 户型名称 |
| area_square_meters | NUMERIC(10,2) | 建筑面积 |
| room_summary | VARCHAR(64) | 户型概要（如"3室2厅1卫"）|
| thumbnail_url | TEXT | 户型图缩略图 URL |
| province | VARCHAR(64) | 省份 |
| city | VARCHAR(64) | 城市 |
| design_id | VARCHAR(64) | 生成方案后的 designId，初始为 NULL |
| created_at | TIMESTAMPTZ | 创建时间 |
| updated_at | TIMESTAMPTZ | 更新时间 |

索引：`(community_id)` — 按小区查户型

### 表 3: `kujiale_structures` — 户型结构数据

| 列名 | 类型 | 说明 |
|------|------|------|
| id | SERIAL PK | 自增主键 |
| plan_id | VARCHAR(64) UNIQUE FK | 对应户型 → `kujiale_floorplans.plan_id` |
| rooms | JSON | 房间列表（tp=room 的元素）|
| walls | JSON | 墙体列表（tp=wall 的元素）|
| openings | JSON | 门窗列表（tp=door/window/opening 的元素）|
| elements | JSON | 其他元素（beam, pillar 等）|
| raw_json | JSON | API 原始 structureInfos 完整响应 |
| created_at | TIMESTAMPTZ | 创建时间 |

索引：无额外索引（通过 plan_id UNIQUE 查找）

### ER 关系

```
kujiale_communities (1) ──→ (N) kujiale_floorplans (1) ──→ (1) kujiale_structures
       community_id                   plan_id
```

## 缓存策略

| 数据类型 | 缓存读取时机 | 缓存写入时机 | 过期策略 |
|----------|------------|------------|---------|
| 小区 | `search_communities()` 先查本地 | API 返回后 upsert | 不过期（小区数据极少变化）|
| 户型 | `search_floorplans()` 按 community_id 先查本地 | API 返回后 upsert | 不过期（户型数据不变）|
| design_id | 获取结构前先查本地 `design_id` | `create_design()` 返回后回填 | 不过期（幂等映射）|
| 结构数据 | `get_structure_mesh()` 先查本地 | API 返回后存入 | 不过期（矢量数据不变）|

### 缓存查找逻辑（以户型搜索为例）

```python
def search_floorplans(community_id, ...):
    # 1. 先查本地：该小区下有缓存的户型吗？
    local = db.query(KujialeFloorplan).filter_by(community_id=community_id).all()
    if local:
        return local  # 命中缓存，不调 API

    # 2. 未命中，调酷家乐 API
    results = kujiale_api.search_floorplans(community_id=community_id, ...)

    # 3. 写入本地
    for item in results:
        db.merge(KujialeFloorplan(plan_id=item.plan_id, ...))
    db.commit()

    return results
```

## 代码改动

### 1. 新建数据库模型 (`app/db/models.py`)

新增三个 SQLAlchemy Model：`KujialeCommunity`, `KujialeFloorplan`, `KujialeStructure`。

### 2. 新建 Alembic migration

创建三张表及索引。

### 3. adapter 层改动 (`app/integrations/kujiale/`)

**base.py** — Protocol 新增方法：
```python
class KujialeAdapter(Protocol):
    # ... 现有方法不变 ...
    def create_design(self, plan_id: str) -> str:
        """调用 /v2/design/creation，返回 designId"""
        ...
```

**real.py** — 新增 `create_design` 方法：
```python
def create_design(self, plan_id: str) -> str:
    params = {**self._auth_params(appuid=self._appuid), "plan_id": plan_id}
    resp = self._client.post(f"{self.BASE_URL}/v2/design/creation", params=params)
    resp.raise_for_status()
    design_id = parse_kujiale_response(resp.json())
    return design_id  # 字符串，如 "3FO4K4VXY2IW"
```

**mock.py** — Mock 版本直接返回 plan_id（在 mock 模式下不需要真正生成方案）。

### 4. 新增缓存仓库 (`app/integrations/kujiale/cache.py`)

封装三张表的读写操作，提供统一的缓存接口：

```python
class KujialeCache:
    def __init__(self, db: Session): ...

    # 小区
    def get_communities(self, city_id: int, keyword: str) -> list[KujialeCommunity] | None
    def save_communities(self, communities: list[...]) -> None

    # 户型
    def get_floorplans_by_community(self, community_id: str) -> list[KujialeFloorplan] | None
    def save_floorplans(self, floorplans: list[...]) -> None

    # design_id
    def get_design_id(self, plan_id: str) -> str | None
    def save_design_id(self, plan_id: str, design_id: str) -> None

    # 结构数据
    def get_structure(self, plan_id: str) -> KujialeStructure | None
    def save_structure(self, plan_id: str, structure: ...) -> None
```

### 5. service 层改动 (`app/domains/floorplans/service.py`)

`FloorPlanService` 注入 `KujialeCache`，在每个方法中增加缓存逻辑：

```python
class FloorPlanService:
    def __init__(self, db_session, adapter, cache: KujialeCache, storage=None):
        ...

    def search_communities(self, area_id, keyword):
        # 查缓存 → 未命中调 API → 存缓存
        cached = self.cache.get_communities(area_id, keyword)
        if cached:
            return cached
        results = self.adapter.search_communities(area_id, keyword)
        self.cache.save_communities(results)
        return results

    def search_floorplans(self, community_id, ...):
        # 同上模式

    def create_snapshots(self, plan_id, plan_metadata=None):
        # 1. 获取户型信息（缓存 or metadata fallback）
        # 2. 三层查找获取结构数据
        # 3. 存入快照表
```

`create_snapshots` 的完整编排（三层查找）：

```python
def create_snapshots(self, plan_id, plan_metadata=None):
    # Step 1: 户型信息
    floorplan = self._resolve_floorplan(plan_id, plan_metadata)

    # Step 2: 三层查找获取结构数据
    mesh = self._resolve_structure(plan_id)

    # Step 3: 存入快照表（现有逻辑不变）
    ...

def _resolve_structure(self, plan_id):
    # 第 1 层：本地结构缓存
    cached = self.cache.get_structure(plan_id)
    if cached:
        return cached

    # 第 2 层：本地有 design_id → 直接用 design_id 调 API
    design_id = self.cache.get_design_id(plan_id)
    if design_id:
        try:
            mesh = self.adapter.get_structure_mesh(design_id)
            self.cache.save_structure(plan_id, mesh)
            return mesh
        except Exception:
            pass  # design_id 失效，降级到第 3 层

    # 第 3 层：调 create_design 拿 design_id → 调 API 获取结构
    try:
        design_id = self.adapter.create_design(plan_id)
        self.cache.save_design_id(plan_id, design_id)
        mesh = self.adapter.get_structure_mesh(design_id)
        self.cache.save_structure(plan_id, mesh)
        return mesh
    except Exception as e:
        log_event("floorplan.resolve_structure.failed", plan_id=plan_id, reason=str(e))
        return KujialeStructureMesh(plan_id=plan_id)
```

### 6. router 层改动 (`app/domains/floorplans/router.py`)

`get_floorplan_service` 注入 `KujialeCache`：

```python
def get_floorplan_service(db_session, adapter, settings):
    cache = KujialeCache(db_session)
    return FloorPlanService(db_session=db_session, adapter=adapter, cache=cache, ...)
```

### 7. mock adapter 改动 (`app/integrations/kujiale/mock.py`)

新增 `create_design` 方法，直接返回 plan_id。

## 效果对比

### 首次使用某户型

```
搜索小区      → 调 API → 存 DB ← 1次 API
搜索户型      → 调 API → 存 DB ← 1次 API
生成方案      → 调 API → 存 DB ← 1次 API（有日配额限制）
获取结构      → 调 API → 存 DB ← 1次 API
                              共 4 次 API 调用
```

### 再次使用同一户型（同一或不同用户）

```
搜索小区      → 查 DB → 命中                  ← 0次 API
搜索户型      → 查 DB → 命中                  ← 0次 API
获取结构      → 第1层：查结构缓存 → 命中       ← 0次 API
                              共 0 次 API 调用
```

### 结构缓存被清除，但 design_id 还在

```
获取结构      → 第1层：结构缓存未命中
              → 第2层：查 design_id → 命中 → 用 design_id 调 API  ← 1次 API
                              共 1 次 API 调用（省掉 create_design）
```

## 每日配额管理

`/v2/design/creation` 有每日限额（商家无特权 20次/天，有特权 100次/天）。

- 结构数据缓存后，同一 planId 不再触发 `create_design`，不消耗配额
- 即使结构缓存被清除，已保存的 `design_id` 也能跳过 `create_design`，只调一次结构 API
- 酷家乐接口本身幂等：同一户型重复调用返回已有 designId，不消耗额外配额
- 日志记录每次 API 调用，便于监控配额使用情况

## 实施任务清单

| # | 任务 | 文件 |
|---|------|------|
| 1 | DB models：新增三个表 | `models.py` |
| 2 | Alembic migration | `migrations/versions/` |
| 3 | KujialeCache 仓库 | `kujiale/cache.py`（新建）|
| 4 | adapter Protocol + create_design | `base.py`, `real.py`, `mock.py` |
| 5 | service 层接入缓存 + 编排 create_design | `service.py` |
| 6 | router 注入 cache | `router.py` |
| 7 | 端到端测试 | 手动验证 |
