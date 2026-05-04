# 任务 4 模拟酷家乐适配器与快照流程实施计划

> **给智能体执行者的要求:** 必需子技能：使用 `superpowers:executing-plans` 按任务逐项执行本计划。所有步骤使用复选框（`- [ ]`）语法追踪进度。

**目标:** 实现模拟酷家乐适配器和户型快照流程，让现有户型搜索与快照 API 从 `501 Not Implemented` 变为返回确定性的 MVP 数据。

**架构:** 所有外部供应商相关逻辑都隔离在 `app.integrations.kujiale` 后面。户型领域服务负责把供应商形态数据映射为现有 API schema，并使用任务 3 已创建的 SQLAlchemy 模型持久化选中的 `FloorPlanSnapshot` 和 `StructureSnapshot`。路由层只作为 HTTP 边界，不承载 mock 数据或持久化逻辑。

**技术栈:** Python 3.12、FastAPI、Pydantic v2、SQLAlchemy 2.x、pytest、FastAPI TestClient。

---

## 范围

本计划只覆盖主 MVP 实施计划中的任务 4：

- 定义 `KujialeAdapter` 协议。
- 实现确定性的模拟酷家乐户型和结构 mesh 数据。
- 实现户型搜索和快照创建领域服务方法。
- 将现有户型路由中的 `501` 占位响应替换为服务调用。
- 添加并运行适配器、服务、路由和既有契约测试。

本任务不得实现用户登录、额度扣减、风格模板、渲染任务创建、渲染状态流转、Celery worker、对象存储或真实酷家乐 API 鉴权。

## 文件

- 新增: `apps/api/app/integrations/kujiale/__init__.py`
- 新增: `apps/api/app/integrations/kujiale/base.py`
- 新增: `apps/api/app/integrations/kujiale/mock.py`
- 新增: `apps/api/app/integrations/kujiale/schemas.py`
- 新增: `apps/api/app/domains/floorplans/service.py`
- 修改: `apps/api/app/domains/floorplans/router.py`
- 测试: `apps/api/tests/integrations/test_kujiale_mock.py`
- 测试: `apps/api/tests/domains/test_floorplan_service.py`
- 测试: `apps/api/tests/api/test_floorplan_routes.py`
- 修改: `docs/superpowers/plans/2026-05-02-ai-interior-platform-mvp-implementation-plan.md`
- 修改: `docs/project-progress.md`

## 数据契约

模拟搜索在 `city=深圳` 且 `community=阳光花园` 时必须返回两个稳定户型：

- `kjl-sz-sunshine-a2`: 阳光花园 A2 户型，89.50 平方米，3室2厅1卫
- `kjl-sz-sunshine-b1`: 阳光花园 B1 户型，112.30 平方米，3室2厅2卫

两个户型的模拟 mesh 都必须包含供应商形态字段：

- `roomInfoList`
- `wallProfile`
- `holeInfoList`
- `elementMeshInfoList`

服务层必须把这些字段映射为现有内部 API 响应字段：

- `rooms`
- `walls`
- `openings`
- `element_mesh_summary`

`raw_snapshot_url` 字段使用确定性的 mock URL，例如 `mock://kujiale/floorplans/<plan_id>/raw.json` 和 `mock://kujiale/floorplans/<plan_id>/mesh.json`。真实对象存储在任务 13 中实现，本任务不提前接入。

## 任务 4.1: 添加酷家乐适配器 Schema 与协议

**文件:**

- 新增: `apps/api/app/integrations/kujiale/__init__.py`
- 新增: `apps/api/app/integrations/kujiale/base.py`
- 新增: `apps/api/app/integrations/kujiale/schemas.py`
- 测试: `apps/api/tests/integrations/test_kujiale_mock.py`

- [x] **步骤 1: 编写失败的适配器接口测试**

新增 `apps/api/tests/integrations/test_kujiale_mock.py`。测试应导入 `KujialeAdapter`、`KujialeFloorPlan`、`KujialeFloorPlanDetail`、`KujialeStructureMesh` 和 `MockKujialeAdapter`。第一个测试实例化 `MockKujialeAdapter`，调用 `search_floorplans(city="深圳", community="阳光花园", keyword=None)`，并断言稳定 plan ID 为 `["kjl-sz-sunshine-a2", "kjl-sz-sunshine-b1"]`。

- [x] **步骤 2: 运行失败的适配器接口测试**

运行：

```bash
cd apps/api
uv run pytest tests/integrations/test_kujiale_mock.py -v
```

预期：失败，因为 `app.integrations.kujiale` 模块和 `MockKujialeAdapter` 尚不存在。

- [x] **步骤 3: 添加供应商数据 Schema**

创建 `apps/api/app/integrations/kujiale/schemas.py`，定义以下 Pydantic 模型：

- `KujialeFloorPlan`
- `KujialeFloorPlanDetail`
- `KujialeStructureMesh`

户型元数据字段使用 snake_case；mesh 部分保留供应商形态的 camelCase 字段。

- [x] **步骤 4: 添加适配器协议**

创建 `apps/api/app/integrations/kujiale/base.py`，定义名为 `KujialeAdapter` 的 `Protocol`，暴露以下方法：

- `search_floorplans(city: str, community: str, keyword: str | None = None) -> list[KujialeFloorPlan]`
- `get_floorplan(plan_id: str) -> KujialeFloorPlanDetail`
- `get_structure_mesh(plan_id: str) -> KujialeStructureMesh`

- [x] **步骤 5: 再次运行适配器接口测试**

运行：

```bash
cd apps/api
uv run pytest tests/integrations/test_kujiale_mock.py -v
```

预期：仍然失败，因为 `MockKujialeAdapter` 尚未实现。

## 任务 4.2: 实现确定性的模拟酷家乐适配器

**文件:**

- 新增: `apps/api/app/integrations/kujiale/mock.py`
- 测试: `apps/api/tests/integrations/test_kujiale_mock.py`

- [x] **步骤 1: 扩展失败的模拟适配器测试**

在 `apps/api/tests/integrations/test_kujiale_mock.py` 中新增测试，覆盖：

- 按户型名称进行大小写不敏感的关键词过滤。
- `get_floorplan("kjl-sz-sunshine-a2")` 返回 A2 户型详情。
- `get_structure_mesh("kjl-sz-sunshine-a2")` 返回非空的 `roomInfoList`、`wallProfile`、`holeInfoList` 和 `elementMeshInfoList`。
- 未知 plan ID 抛出 `KeyError`。

- [x] **步骤 2: 运行扩展后的模拟适配器测试**

运行：

```bash
cd apps/api
uv run pytest tests/integrations/test_kujiale_mock.py -v
```

预期：失败，因为模拟行为尚未实现。

- [x] **步骤 3: 实现模拟适配器**

在 `apps/api/app/integrations/kujiale/mock.py` 中实现 `MockKujialeAdapter`，使用内存常量保存两个模拟户型，以及每个户型对应的一份确定性 mesh。过滤规则必须保持确定性：

- `city` 去除前后空格后必须精确匹配。
- `community` 在 `community_name` 中命中即可匹配。
- `keyword` 在 `name` 或 `room_summary` 中命中即可匹配；`None` 或空字符串不参与过滤。

- [x] **步骤 4: 运行模拟适配器测试**

运行：

```bash
cd apps/api
uv run pytest tests/integrations/test_kujiale_mock.py -v
```

预期：通过。

## 任务 4.3: 实现户型服务与快照持久化

**文件:**

- 新增: `apps/api/app/domains/floorplans/service.py`
- 测试: `apps/api/tests/domains/test_floorplan_service.py`

- [x] **步骤 1: 编写失败的户型服务测试**

创建 `apps/api/tests/domains/test_floorplan_service.py`。测试使用内存 SQLite SQLAlchemy session 和 `MockKujialeAdapter`。

覆盖：

- `search_floorplans` 将模拟户型映射为现有 `FloorPlanSearchResult` schema。
- `create_snapshots("kjl-sz-sunshine-a2")` 持久化一条 `floor_plan_snapshots` 记录和一条 `structure_snapshots` 记录。
- 返回的 `CreateSnapshotResponse` 中 `floor_plan_snapshot.id` 与 `structure_snapshot.floor_plan_snapshot_id` 匹配。
- 未知 plan ID 抛出服务层 not-found 错误。

- [x] **步骤 2: 运行失败的服务测试**

运行：

```bash
cd apps/api
uv run pytest tests/domains/test_floorplan_service.py -v
```

预期：失败，因为 `app.domains.floorplans.service` 尚不存在。

- [x] **步骤 3: 实现户型服务**

创建 `apps/api/app/domains/floorplans/service.py`，包含：

- `FloorPlanNotFoundError`
- `FloorPlanService`
- `search_floorplans(city, community, keyword)`
- `create_snapshots(plan_id)`

使用 `uuid.uuid4()` 生成本地快照 ID。持久化 SQLAlchemy `FloorPlanSnapshot` 和 `StructureSnapshot` 模型记录，提交事务，并返回现有 Pydantic `CreateSnapshotResponse` schema。当适配器找不到 plan 时回滚事务，并抛出 `FloorPlanNotFoundError`。

- [x] **步骤 4: 运行服务测试**

运行：

```bash
cd apps/api
uv run pytest tests/domains/test_floorplan_service.py -v
```

预期：通过。

## 任务 4.4: 将户型路由接入服务

**文件:**

- 修改: `apps/api/app/domains/floorplans/router.py`
- 测试: `apps/api/tests/api/test_floorplan_routes.py`
- 测试: `apps/api/tests/api/test_openapi_contract.py`

- [x] **步骤 1: 编写失败的路由测试**

创建 `apps/api/tests/api/test_floorplan_routes.py`。使用 FastAPI TestClient，并把数据库 session dependency 覆盖为内存 SQLite。

覆盖：

- `GET /api/v1/floorplans/search?city=深圳&community=阳光花园` 返回 HTTP 200 和两个稳定 plan ID。
- `POST /api/v1/floorplans/kjl-sz-sunshine-a2/snapshots` 返回 HTTP 200，且包含 `floor_plan_snapshot` 和 `structure_snapshot`。
- `POST /api/v1/floorplans/not-found/snapshots` 返回 HTTP 404。

- [x] **步骤 2: 运行失败的路由测试**

运行：

```bash
cd apps/api
uv run pytest tests/api/test_floorplan_routes.py -v
```

预期：失败，因为路由仍返回 `501 Not Implemented`。

- [x] **步骤 3: 用服务调用替换路由占位逻辑**

修改 `apps/api/app/domains/floorplans/router.py`：

- 移除 `501 Not Implemented` 行为。
- 添加 `get_kujiale_adapter`、`get_floorplan_service` 和 `get_db_session` 依赖。
- 当 `Settings.kujiale_mode == "mock"` 时使用 `MockKujialeAdapter`。
- 当服务抛出 `FloorPlanNotFoundError` 时返回 `404`。
- 保持现有路径和 response model 不变。

- [x] **步骤 4: 运行路由与 OpenAPI 契约测试**

运行：

```bash
cd apps/api
uv run pytest tests/api/test_floorplan_routes.py tests/api/test_openapi_contract.py -v
```

预期：通过，且现有 OpenAPI 路径仍然存在。

## 任务 4.5: 最终验证与文档更新

**文件:**

- 修改: `docs/superpowers/plans/2026-05-02-ai-interior-platform-mvp-implementation-plan.md`
- 修改: `docs/project-progress.md`
- 修改: `docs/superpowers/plans/2026-05-04-task-4-kujiale-mock-snapshots-implementation-plan.md`

- [x] **步骤 1: 运行任务 4 验证集合**

运行：

```bash
cd apps/api
uv run pytest tests/test_health.py tests/domains/test_render_status.py tests/api/test_openapi_contract.py tests/db/test_models.py tests/integrations/test_kujiale_mock.py tests/domains/test_floorplan_service.py tests/api/test_floorplan_routes.py -v
```

预期：所选后端测试全部通过。

- [x] **步骤 2: 更新主 MVP 计划中的任务状态**

验证通过后，更新主 MVP 计划：

- 将任务 4 `状态:` 改为 `已完成`。
- 将任务 4 步骤 1 到步骤 5 标记为 `- [x]`。
- 将下一项任务标记移动到任务 5，设置为 `状态: 未开始（下一项）`。

- [x] **步骤 3: 更新本任务级计划**

将本文件中已完成的步骤标记为 `- [x]`。未验证或阻塞的步骤保持未勾选，并在最终交付说明中记录阻塞原因。

- [x] **步骤 4: 更新项目进度**

更新 `docs/project-progress.md`，记录任务 4 已完成，概述模拟酷家乐适配器和快照流程，并列出已通过的验证命令。

- [x] **步骤 5: 最终交付说明**

交付说明必须包含：

- 完成了什么。
- 修改了哪些关键文件。
- 执行了哪些验证命令和结果。
- 主实施计划和本任务级计划是否已更新。
- 是否存在遗留阻塞或下一步建议。
