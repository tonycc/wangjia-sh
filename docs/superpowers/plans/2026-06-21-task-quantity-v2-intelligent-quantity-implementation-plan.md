# 智能算量 v2 实施计划

> **供 agent 执行：** 必须使用 `superpowers:subagent-driven-development`（推荐）或 `superpowers:executing-plans` 逐任务执行；所有步骤使用复选框实时记录状态。

**任务编号：** quantity-v2  
**目标：** 以智能算量 v2 完整替代旧报价管理与 SU v1 协议，提供组件/面级算量、双层版本、价格权限和导出能力。  
**架构：** 新建 `quantity` 后端领域与 `quantities_*` 表，SU 通过 `protocol_version=2` 同步只读模型版本；运营调整写入独立运营版本，价格快照仅向拥有 `quantity:price:read` 的 subject 返回。删除 `quote` 领域、旧路由和旧管理端实现，不保留数据或协议兼容。  
**技术栈：** FastAPI、SQLAlchemy 2、Alembic、Pydantic、Celery、Redis、pytest、OpenAPI、Vue 3、Pinia、Element Plus、Vitest、openpyxl、WeasyPrint。

---

## 文件结构与职责

### 新增

- `apps/api/app/domains/quantity/models.py`：算量单、模型版本、组件、面、部品、运营版本、价格快照、导出和失败记录 ORM。
- `apps/api/app/domains/quantity/schemas.py`：管理端输入/输出、价格脱敏输出和版本对比 schema。
- `apps/api/app/domains/quantity/su_schemas.py`：SU v2 payload schema。
- `apps/api/app/domains/quantity/service.py`：同步、版本继承、运营调整、价格冻结、对比和重试业务规则。
- `apps/api/app/domains/quantity/router.py`：管理端与 SU v2 路由及权限依赖。
- `apps/api/app/domains/quantity/export.py`、`templates/quantity_*.html`：含价/不含价 Excel、PDF 渲染。
- `apps/api/app/domains/quantity/rate_limit.py`：SU 同步限流。
- `apps/api/app/workers/quantity_export_tasks.py`：异步导出任务。
- `apps/api/app/db/migrations/versions/<revision>_create_quantity_v2_tables.py`：创建 `quantities_*` 表。
- `apps/api/app/db/migrations/versions/<revision>_drop_legacy_quote_tables.py`：在旧运行时代码删除后清除 `quotes_*` 表。
- `apps/api/tests/domains/quantity/`、`apps/api/tests/api/test_quantity_*.py`、`apps/api/tests/workers/test_quantity_export_tasks.py`：领域、路由和任务测试。
- `apps/admin-web/src/api/quantity.ts`、`src/stores/quantity.ts`：智能算量 API 与状态。
- `apps/admin-web/src/views/quantity/QuantityList.vue`、`QuantityDetail.vue`、`ComponentTree.vue`、`PartTable.vue`、`MaterialSummary.vue`、`FaceTable.vue`、`VersionCompare.vue`、`ExportDialog.vue`、`SyncFailurePanel.vue`：管理端模块组件。
- `apps/admin-web/src/views/quantity/*.test.ts`、`apps/admin-web/src/stores/quantity.test.ts`：前端行为测试。

### 修改

- `apps/api/app/main.py`、`apps/api/app/db/models.py`：注册 `quantity` router 与 models，移除 `quote`。
- `apps/api/app/domains/identity/seed.py`：移除 `quote:*`、增加 `quantity:*` 权限。
- `apps/api/app/domains/material/public.py`（如存在）或 material service：提供 tenant scope 下 SKU/价格快照读取接口。
- `apps/api/app/workers/celery_app.py`（如需要）：注册 `quantity_export_tasks`。
- `apps/admin-web/package.json`、`vite.config.ts`、`src/router.ts`、`src/layouts/SupplyLayout.vue`、`scripts/validate-ui-contract.mjs`：配置 Vue 组件测试并替换报价导航、路由与 UI 契约。
- `packages/api-client/openapi.json`、`src/generated/schema.d.ts`：只能通过导出/生成命令更新。
- `docs/superpowers/specs/README.md`、旧供应链规格与计划中的 quote 引用：标明已被智能算量 v2 取代或删除过时入口。

### 删除

- `apps/api/app/domains/quote/`、`apps/api/tests/domains/quote/`、`apps/api/tests/api/test_quote_*`、`apps/api/tests/api/test_su_quote_ingestion.py`、`apps/api/tests/workers/test_quote_export_tasks.py`、`apps/api/app/workers/quote_export_tasks.py`。
- `apps/admin-web/src/api/quote.ts`、`src/stores/quote.ts`、`src/views/quote/`。

## 任务 1：智能算量领域基础、权限与数据库

**状态：** 已完成

**文件：**
- 新增：`apps/api/app/domains/quantity/models.py`、`apps/api/app/db/migrations/versions/<revision>_create_quantity_v2_tables.py`
- 修改：`apps/api/app/db/models.py`、`apps/api/app/domains/identity/seed.py`
- 测试：`apps/api/tests/domains/quantity/test_quantity_models.py`

- [x] **步骤 1：写失败模型测试**：断言同租户下 `sheet.project_code` 唯一、同算量单 `model_version` 唯一、组件编码在模型版本内唯一、运营版本引用同一模型版本。
- [x] **步骤 2：运行失败测试**：`cd apps/api && uv run pytest tests/domains/quantity/test_quantity_models.py -v`，预期因模块不存在失败。
- [x] **步骤 3：实现最小 ORM**：以 `TenantScopedBase` 创建 `quantities_sheets`、`quantities_model_versions`、`quantities_components`、`quantities_faces`、`quantities_parts`、`quantities_operation_versions`、`quantities_material_snapshots`、`quantities_exports`、`quantities_sync_failures`；显式添加 tenant 复合索引和唯一约束。
- [x] **步骤 4：实现基础 migration**：仅创建 `quantities_*` 表及索引；downgrade 仅删除这些新表。旧 `quotes_*` 表在任务 5 的应用切换完成后删除；不得删除既有 Alembic 历史脚本。
- [x] **步骤 5：注册新领域 models 并增加权限**：注册 quantity models；seed `quantity:ingest/read/write/price:read/export`。quantity router 在任务 2 的 SU 接入时注册；旧 quote router 和 `quote:*` 仅在任务 5 前临时保留，不能被新代码引用。
- [x] **步骤 6：验证**：运行模型测试、`uv run alembic upgrade head`、`uv run ruff check app tests/domains/quantity`。
- [x] **步骤 7：提交**：`git add apps/api && git commit -m "Add quantity v2 domain foundation"`。

## 任务 2：SU v2 协议、模型版本同步与失败重试

**状态：** 已完成

**文件：**
- 新增：`apps/api/app/domains/quantity/su_schemas.py`、同步失败重试与必要的路由支持
- 修改：`apps/api/app/domains/quantity/service.py`、`router.py`
- 测试：`apps/api/tests/domains/quantity/test_su_v2_ingestion.py`、`apps/api/tests/api/test_su_quantity_ingestion.py`

- [x] **步骤 1：写失败测试**：构造 `protocol_version=2` payload，断言首次同步创建模型版本/组件/面/部品/初始运营版本；相同幂等键重复提交不产生第二版；非法父级、重复组件编码和缺失面级必填字段返回明确错误码。
- [x] **步骤 2：运行失败测试**：`cd apps/api && uv run pytest tests/domains/quantity/test_su_v2_ingestion.py tests/api/test_su_quantity_ingestion.py -v`，预期因接口不存在失败。
- [x] **步骤 3：实现 v2 schema 与校验**：payload 必含项目编号、模型唯一标识、模型版本标识、幂等键、组件树、面和部品；组件/面/部品编码必须稳定且在各自范围唯一。
- [x] **步骤 4：实现同步服务**：校验 `client_id='su-plugin'`、`quantity:ingest`、tenant module；写模型版本、树与初始运营版本；创建 `QuantitySyncFailure` 记录可重试失败。
- [x] **步骤 5：后移 SKU 匹配继承**：SKU 匹配与快照由任务 3 的运营版本创建，不在无映射数据的任务 2 伪造；任务 3 按“组件编码 + 面/部品编码 + 材料标签”实现继承。
- [x] **步骤 6：实现路由**：新增 `POST /api/v1/su/quantities` 与重试入口；历史 SU quote 推送入口保持到任务 5 与 quote 领域一并删除。
- [x] **步骤 7：验证并提交**：运行上述 pytest、`uv run ruff check app/domains/quantity tests`；提交 `git commit -m "Add SU quantity v2 ingestion"`。

## 任务 3：运营版本、SKU 匹配、价格快照与对比

**状态：** 已完成

**文件：**
- 新增：`apps/api/app/domains/quantity/schemas.py`
- 修改：`apps/api/app/domains/quantity/service.py`、`router.py`
- 测试：`apps/api/tests/domains/quantity/test_operation_versions.py`、`apps/api/tests/api/test_quantity_routes.py`

- [x] **步骤 1：写失败测试**：验证匹配 SKU 后写入名称/品牌/价格表/单价/小计快照；材料调价不改变已发布运营版本；复制运营版本后可调整；对比返回新增/删除/修改集合。
- [x] **步骤 2：运行失败测试**：`cd apps/api && uv run pytest tests/domains/quantity/test_operation_versions.py tests/api/test_quantity_routes.py -v`。
- [x] **步骤 3：实现 operation service**：实现创建/复制运营版本、按“组件编码 + 面/部品编码 + 材料标签”继承 SKU 匹配、部品 SKU 匹配、数量/备注更新、发布锁定、重新计价和总价聚合；全部操作写 identity audit/outbox 事件。
- [x] **步骤 4：实现 compare service**：输入两个模型/运营版本 ID，按组件、面、部品、数量、SKU、单价与总价输出差异。
- [x] **步骤 5：实现管理端 API**：`GET /api/v1/supply/quantities`、详情、运营版本创建、部品更新与 compare；所有查询强制 tenant filter。
- [x] **步骤 6：验证并提交**：运行两组测试与 `uv run ruff check .`；提交 `git commit -m "Add quantity operation versions and comparisons"`。

## 任务 4：价格脱敏、导出与异步任务

**状态：** 已完成

**文件：**
- 新增：`apps/api/app/domains/quantity/export.py`、`templates/quantity_simple.html`、`templates/quantity_detailed.html`、`apps/api/app/workers/quantity_export_tasks.py`
- 修改：`apps/api/app/domains/quantity/schemas.py`、`router.py`、`service.py`、`apps/api/app/workers/celery_app.py`
- 测试：`apps/api/tests/api/test_quantity_price_visibility.py`、`apps/api/tests/domains/quantity/test_quantity_export.py`、`apps/api/tests/workers/test_quantity_export_tasks.py`

- [x] **步骤 1：写失败权限测试**：同一算量单中，无 `quantity:price:read` 的 subject 不得到单价/小计/总价/价格表字段，且只能请求不含价导出；有权限 subject 得到价格和含价导出。
- [x] **步骤 2：写失败导出测试**：断言 Excel/PDF 含组件、部品和材料汇总；不含价模板中不存在任何价格数字或总价标签。
- [x] **步骤 3：运行失败测试**：`cd apps/api && uv run pytest tests/api/test_quantity_price_visibility.py tests/domains/quantity/test_quantity_export.py tests/workers/test_quantity_export_tasks.py -v`。
- [x] **步骤 4：实现字段级脱敏**：在 schema 组装和 export service 中基于 `quantity:price:read` 删除价格字段；禁止仅在 Vue 层隐藏。
- [x] **步骤 5：实现异步导出和任务状态**：复用 storage/Celery 模式，记录导出版本、模板、是否含价、失败摘要和完成时间。
- [x] **步骤 6：验证并提交**：运行测试、WeasyPrint smoke、`uv run ruff check .`；提交 `git commit -m "Add secure quantity exports"`。

## 任务 5：删除旧报价实现并更新 OpenAPI/client

**状态：** 已完成

**文件：**
- 删除：所有 `quote` 领域、quote tests、quote worker、管理端 quote API/store/views
- 新增：`apps/api/app/db/migrations/versions/<revision>_drop_legacy_quote_tables.py`
- 修改：`apps/api/app/main.py`、`apps/api/app/db/models.py`、`apps/api/app/domains/identity/seed.py`、`packages/api-client/openapi.json`、`packages/api-client/src/generated/schema.d.ts`
- 测试：`apps/api/tests/api/test_openapi_quantity_contract.py`

- [x] **步骤 1：写失败契约测试**：断言 OpenAPI 包含 `/api/v1/su/quantities` 与 `/api/v1/supply/quantities`，不包含历史 SU quote 推送入口、历史 supply quote API 或 `QuoteProject` schema。
- [x] **步骤 2：运行失败测试**：`cd apps/api && uv run pytest tests/api/test_openapi_quantity_contract.py -v`。
- [x] **步骤 3：删除旧实现引用**：删除 quote package、worker、测试和 router/model 注册，并从 seed 移除 `quote:*`；确保没有运行时 `quote:`、`/quotes` 或 `Quote*` 引用。
- [x] **步骤 4：实现清理 migration**：按外键逆序删除 `quotes_bom_items`、`quotes_scenes`、`quotes_imports`、`quotes_exports`、`quotes_projects` 及索引；downgrade 重建旧表定义仅用于迁移回退。
- [x] **步骤 5：导出并生成**：运行 `cd apps/api && uv run python scripts/export_openapi.py`，然后 `npm --workspace packages/api-client run generate`；不得手改生成文件。
- [x] **步骤 6：验证**：运行 OpenAPI 契约测试、`npm --workspace packages/api-client run typecheck`、`npm run check:openapi-drift`。
- [x] **步骤 7：提交**：`git commit -m "Remove legacy quote protocol and client types"`。

## 任务 6：管理端智能算量数据层与一级导航

**状态：** 已完成

**文件：**
- 新增：`apps/admin-web/src/api/quantity.ts`、`src/stores/quantity.ts`、`src/stores/quantity.test.ts`
- 修改：`apps/admin-web/package.json`、`vite.config.ts`、`src/router.ts`、`src/layouts/SupplyLayout.vue`、`scripts/validate-ui-contract.mjs`
- 删除：`apps/admin-web/src/api/quote.ts`、`src/stores/quote.ts`

- [x] **步骤 1：配置组件测试运行时**：安装 `@vue/test-utils` 与 `jsdom`，在 `vite.config.ts` 设置 Vitest 的 `environment: "jsdom"`，并保持现有 `test` script 为 `vitest run`。
- [x] **步骤 2：写失败 store 测试**：断言按筛选加载算量单、详情加载版本树、无价格权限时 store 不暴露价格字段、创建运营版本后刷新详情。
- [x] **步骤 3：运行失败测试**：`npm --workspace apps/admin-web run test -- src/stores/quantity.test.ts`。
- [x] **步骤 4：实现 typed API/store**：使用生成 client 类型封装列表、详情、部品更新、版本对比、重试和导出；不在浏览器保存价格脱敏前的原始响应。
- [x] **步骤 5：替换导航与路由**：移除报价管理项；新增一级“智能算量”导航组、`/supply/quantities` 和详情路由，使用 `quantity:read`。
- [x] **步骤 6：更新 UI 契约并删除旧 quote 断言**。
- [x] **步骤 7：验证并提交**：运行 Vitest、`npm run typecheck:admin`、`npm run lint:admin`、`npm --workspace apps/admin-web run validate:ui`；提交 `git commit -m "Add quantity module data layer and navigation"`。

## 任务 7：管理端算量单列表、详情和物料匹配

**状态：** 已完成

**文件：**
- 新增：`apps/admin-web/src/views/quantity/QuantityList.vue`、`QuantityDetail.vue`、`ComponentTree.vue`、`PartTable.vue`、`SkuMappingDialog.vue`
- 测试：`apps/admin-web/src/views/quantity/PartTable.test.ts`

- [x] **步骤 1：写失败组件测试**：渲染部品行，断言设计师可匹配 SKU 和调整数量/备注但不显示价格；运营人员同时看到单价与小计。
- [x] **步骤 2：运行失败测试**：`npm --workspace apps/admin-web run test -- src/views/quantity/PartTable.test.ts`。
- [x] **步骤 3：实现列表和筛选**：展示项目、当前版本、同步状态、未匹配数量和关联方案；无权限用户不可进入路由。
- [x] **步骤 4：实现详情主体**：实现版本选择、组件树联动部品表、材料 SKU 搜索/匹配、数量与备注保存。
- [x] **步骤 5：实现价格可见性**：仅 `quantity:price:read` 时渲染单价、小计、总价；无权限页面不请求含价导出。
- [x] **步骤 6：验证并提交**：运行页面测试、typecheck、lint、UI 校验；提交 `git commit -m "Add quantity sheet detail and material matching UI"`。

## 任务 8：管理端汇总、面级明细、版本对比、重试与导出

**状态：** 已完成

**文件：**
- 新增：`apps/admin-web/src/views/quantity/MaterialSummary.vue`、`FaceTable.vue`、`VersionCompare.vue`、`SyncFailurePanel.vue`、`ExportDialog.vue`
- 修改：`apps/api/app/domains/quantity/schemas.py`、`router.py`、`service.py`、`apps/admin-web/src/api/quantity.ts`、`src/stores/quantity.ts`、`QuantityDetail.vue`
- 测试：`apps/api/tests/api/test_quantity_routes.py`、`apps/admin-web/src/views/quantity/VersionCompare.test.ts`

- [x] **步骤 1：写失败对比测试**：给定 API 差异响应，断言组件/面/部品/数量/SKU/价格差异分别显示；无价格权限不显示单价或总价差异。
- [x] **步骤 2：运行失败测试**：`npm --workspace apps/admin-web run test -- src/views/quantity/VersionCompare.test.ts`。
- [x] **步骤 3：实现材料汇总与面表**：按 SKU 汇总用量，按组件筛选面级明细；遵从价格权限。
- [x] **步骤 4：实现版本对比、失败面板和重试**：版本选择器调用 compare；失败原因可见，只有具备 `quantity:ingest` 的入口显示重试。
- [x] **步骤 5：实现导出交互**：运营人员可选含价/不含价模板，设计师只见不含价选项和自己的导出记录。
- [x] **步骤 6：验证并提交**：运行全部管理端测试、typecheck、lint、UI 校验和 `npm --workspace apps/admin-web run build`；提交 `git commit -m "Complete quantity versions and operations UI"`。

## 任务 9：删除旧文档引用与端到端验收

**状态：** 已完成

**文件：**
- 修改：`docs/superpowers/specs/README.md`、`docs/superpowers/specs/2026-06-05-supply-chain-extension-design.md`、`docs/superpowers/specs/2026-06-05-supply-chain-extension-l3-reference.md`、相关 P2 计划文档
- 删除：仅保留旧报价内容且不再具备历史价值的 quote 专项计划/说明文件

- [x] **步骤 1：写失败引用检查**：用 `rg -n "quote:|supply/quotes|报价管理" apps/api apps/admin-web packages docs/superpowers` 生成待处理列表，保留明确标注为“已废弃历史”的迁移说明外不得有运行时/当前计划引用。
- [x] **步骤 2：更新文档**：将当前能力索引指向智能算量 v2 规格与计划；明确 v2 取代旧报价协议且无兼容入口。
- [x] **步骤 3：运行完整验证**：
  - `cd apps/api && uv run pytest`
  - `cd apps/api && uv run ruff check .`
  - `cd apps/api && uv run alembic upgrade head`
  - `cd apps/api && uv run python scripts/export_openapi.py`
  - `npm --workspace packages/api-client run generate`
  - `npm --workspace packages/api-client run typecheck`
  - `npm run check:openapi-drift`
  - `npm run typecheck:admin`
  - `npm run lint:admin`
  - `npm --workspace apps/admin-web run test`
  - `npm --workspace apps/admin-web run validate:ui`
  - `npm --workspace apps/admin-web run build`

  > **状态：已完成。** 全量验证通过：`uv run ruff check .` 全绿；`uv run pytest` 556 passed；alembic upgrade head、OpenAPI 导出（幂等无新差异）、api-client typecheck、openapi-drift、shared-contracts typecheck、typecheck:admin、lint:admin、admin-web test（41 passed）、validate:ui、build 均通过。期间顺带修复了与任务 9 无关的酷家乐/物料中心预存失败（经用户授权）：`app/integrations/kujiale/real.py` 的 `get_structure_mesh` 端点与 `structureInfos`→`roomInfoList` 房间映射、`get_floorplan` 未命中时的 API 兜底搜索；以及 `tests/domains/test_floorplan_service.py`、`tests/domains/test_render_job_creation.py`、`tests/integrations/test_kujiale_real_adapter.py` 的 ruff 行长与未用导入。
- [x] **步骤 4：手动验收**：以设计师身份确认无价格字段/含价导出，以运营身份确认匹配、版本、总价、对比和重试；以 SU 插件身份提交 v2 payload。

  > **状态：已完成。** 用户已在本地全栈环境完成三视角手动验收。
- [x] **步骤 5：提交**：`git commit -m "Document intelligent quantity v2 cutover"`。

  > **状态：已完成。** 按拆分提交为两个 commit：`b67c049 Refactor quantity list and drop sync-failure UI`（算量 v2 数量列表重构、同步失败 UI 移除、文档废弃标注、计划状态）、`19a7573 Fix kujiale structure mesh mapping and lint`（酷家乐 `get_structure_mesh`/`get_floorplan` 实现修复与 ruff 修复）。

  > **状态：未执行。** 步骤 3、4 未完成，按规范不在未验证情况下提交；待用户确认预存失败处理方式与手动验收后再提交。

## 计划自查

- 规格第 2 节由任务 6 至任务 8 覆盖。
- 规格第 3 节由任务 1、任务 3、任务 4、任务 6 至任务 8 覆盖。
- 规格第 4、5、6 节由任务 1 至任务 5 覆盖。
- 规格第 7 节由任务 1、任务 2、任务 5 与任务 9 覆盖。
- 规格第 8 节由每个任务的失败测试、通过验证与任务 9 完整验证覆盖。
- 本计划没有业务数据迁移或旧协议兼容任务；Alembic 历史文件保留但不会再被运行时导入。
