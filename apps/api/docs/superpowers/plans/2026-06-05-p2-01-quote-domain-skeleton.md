# P2-01 Quote Domain Skeleton 实施计划

> **Agent 执行要求:** REQUIRED SUB-SKILL: 使用 `superpowers:subagent-driven-development`（推荐）或 `superpowers:executing-plans` 按任务逐项实施本计划。步骤使用 checkbox（`- [ ]`）跟踪状态。

状态: 已完成

**目标:** 建立 Quote 后端最小骨架，落地报价项目、导入批次、场景、BoM、导出记录 5 张表和 quote read/write 基础服务，为 SU ingest、BoM UI、SKU 映射与导出提供稳定领域模型。

**前置依赖:** Phase 0 IAM/RBAC 完成；P1 Material 后端与 supply-web 已完成并通过 OpenAPI / api-client / drift 验证；`platform_outbox` 已由 P1 创建，如未存在则本 plan 必须补完整 L3 §5.2 schema。Quote migration 必须接在 P1 Material migration 之后；当前 P1 Material revision 为 `53ae31dc2329`，P2 quote migration 的 `down_revision` 应为 `53ae31dc2329`。

**架构:** 新增 `quote` domain，所有 quote 业务表继承 P0 `TenantScopedBase`，所有 service 查询强制按 `tenant_id` 过滤。p2-01 只实现 quote 表、只读详情/列表、BoM 基础编辑和 archive/delete，不实现 SU ingest、SKU 映射、异步导出 worker；但 schema 需提前容纳这些后续能力。

**技术栈:** FastAPI、Pydantic、SQLAlchemy 2、Alembic、PostgreSQL、pytest、ruff、OpenAPI、openapi-typescript。

**上游依据:** [主 spec §8.3 Quote 域](../specs/2026-06-05-supply-chain-extension-design.md#83-quote-域)、[主 spec §9.4 Phase 2](../specs/2026-06-05-supply-chain-extension-design.md#94-phase-2quote-域2-3-周)、[L3 ref §4.1 Quote 表 schema](../specs/2026-06-05-supply-chain-extension-l3-reference.md#41-quote-域表-schema)、[L3 ref §4.4 supply quote API](../specs/2026-06-05-supply-chain-extension-l3-reference.md#44-supply-quote-api-详细规格)。

---

## 范围

- 新增 5 张 Quote 表：`quotes_projects`、`quotes_imports`、`quotes_scenes`、`quotes_bom_items`、`quotes_exports`。
- 新增 `quote` domain 后端骨架：models、schemas、service、router、errors。
- 实现 supply-web 用的 quote 列表、详情、BoM 行数量/备注编辑、报价归档、报价软删除 API。
- 接入 P0 IAM：读接口 `quote:read`，BoM 编辑/归档/删除 `quote:write`。
- 写操作记录 identity audit：BoM 编辑、报价归档、报价删除。
- 保持 Quote → Material 单向依赖：本 plan 不修改 Material domain。

## 不做

- 不实现 `POST /api/v1/su/quotes`，留给 p2-02。
- 不实现 SKU 映射和价格快照写入，留给 p2-04。
- 不实现 Excel/PDF 导出 worker、模板和下载链接，留给 p2-04。
- 不实现 Analytics projector 或 Outbox publisher，留给 P3。
- 不实现 Quote 版本对比、审批流、整体调价、AI 映射建议。

## 预计涉及文件

- `apps/api/app/domains/quote/__init__.py`
- `apps/api/app/domains/quote/models.py`
- `apps/api/app/domains/quote/schemas.py`
- `apps/api/app/domains/quote/service.py`
- `apps/api/app/domains/quote/router.py`
- `apps/api/app/domains/quote/errors.py`
- `apps/api/app/db/models.py`
- `apps/api/app/main.py`
- `apps/api/app/db/migrations/versions/<revision>_add_quote_domain_tables.py`
- `apps/api/tests/domains/quote/test_quote_models.py`
- `apps/api/tests/domains/quote/test_quote_service.py`
- `apps/api/tests/api/test_quote_routes.py`
- `apps/api/tests/api/test_openapi_contract.py`
- `packages/api-client/openapi.json`
- `packages/api-client/src/generated/schema.d.ts`

## API 清单

| 接口 | 作用 | 鉴权 |
| --- | --- | --- |
| `GET /api/v1/supply/quotes` | 报价项目列表、搜索、筛选、分页 | `quote:read` |
| `GET /api/v1/supply/quotes/{quote_id}` | 报价详情：项目、active import、场景树、BoM、金额汇总 | `quote:read` |
| `PATCH /api/v1/supply/quotes/{quote_id}/bom/{item_id}` | 修改 BoM 行数量、备注 | `quote:write` |
| `POST /api/v1/supply/quotes/{quote_id}/archive` | 报价归档 | `quote:write` |
| `DELETE /api/v1/supply/quotes/{quote_id}` | 报价软删除 | `quote:write` |

## 数据与行为约束

- `quotes_projects.code` 在同 tenant 内唯一；冲突返回 `409 CODE_EXISTS`。
- `QuoteProject.status` 使用 `active|archived`；软删除写 `deleted_at`，默认列表不返回。
- `QuoteImport.status` 使用 `active|superseded`；同一项目最多一个 active import。
- 所有 quote 表查询必须带 `tenant_id`；跨租户 quote/import/scene/bom/export 一律返回 `404 NOT_FOUND`。
- BoM 行金额按快照字段计算：`subtotal = quantity * unit_price_snapshot`；未映射 SKU 时 subtotal 为 `null`，不阻断保存。
- BoM `quantity`、`area_m2`、`unit_price_snapshot`、`subtotal` 在数据库和 service 内统一使用 `Decimal`；SU payload 中的数字字符串由 Pydantic schema 在入口转换并校验精度，禁止在渲染或前端层做隐式字符串乘法。
- 详情响应只展示 active import；历史 import 物理保留但本期不做版本切换 UI。
- 归档/删除只作用于 `quotes_projects`，不物理删除 imports/scenes/bom/exports。

## 实施步骤

- [x] 1. 阅读 P1 Material 的 `TenantScopedBase`、router、service、audit 写法，确认 quote domain 命名、migration revision 链和 OpenAPI 导出流程。
- [x] 2. 编写 `test_quote_models.py`，覆盖 5 张表字段、tenant_id、唯一约束、FK、默认状态、索引和软删除字段。
- [x] 3. 实现 `quote/models.py`，并在 `app/db/models.py` 注册；若 `platform_outbox` 已存在，只引用现有 outbox，不重复建表。
- [x] 4. 新增 Alembic migration，创建 5 张 quote 表；确认 migration 文件中 `down_revision = '53ae31dc2329'`，再运行 `cd apps/api && uv run alembic upgrade head`。
- [x] 5. 编写 `test_quote_service.py`，覆盖项目 upsert、列表筛选、详情汇总、BoM 行编辑、archive/delete、跨租户 404、active import 查询。
- [x] 6. 实现 `quote/errors.py` 与 `quote/service.py`，所有方法接收 `tenant_id` 和 `CurrentSubject`，禁止只按裸 ID 查询。
- [x] 7. 编写 `test_quote_routes.py`，覆盖 `quote:read`、`quote:write`、分页上限、错误码、OpenAPI path 暴露。
- [x] 8. 实现 `quote/schemas.py` 与 `quote/router.py`，并在 `app/main.py` 注册 router；schema 明确将 SU/API 输入中的数字字符串转换为 `Decimal`，响应按既有 API 契约序列化。
- [x] 9. 接入 audit：`quote.bom.update`、`quote.archive`、`quote.delete` 写入 `identity_audit_events`，包含 quote_id、item_id、before/after payload diff。
- [x] 10. 导出 OpenAPI，重新生成 `packages/api-client` 类型，运行 drift/typecheck。
- [x] 11. 运行全量后端 pytest 与 ruff，确认 P0/P1 不回归。
- [x] 12. 更新本 plan 状态与 checklist，提交 P2-01 完成基线。

## 验证方式

- [x] `cd apps/api && uv run alembic upgrade head`
- [x] `rg "down_revision = '53ae31dc2329'" apps/api/app/db/migrations/versions/*quote*`
- [x] `cd apps/api && uv run pytest tests/domains/quote tests/api/test_quote_routes.py`
- [x] `cd apps/api && uv run pytest tests/domains/material tests/api/test_material_routes.py tests/domains/outbox`
- [x] `cd apps/api && uv run pytest`
- [x] `cd apps/api && uv run ruff check .`
- [x] `cd apps/api && uv run python scripts/export_openapi.py`
- [x] `npm --workspace packages/api-client run generate`
- [x] `npm --workspace packages/api-client run typecheck`
- [x] `npm --workspace packages/shared-contracts run typecheck`
- [x] `npm run check:openapi-drift`
- [x] `git diff --check`

## 退出条件

- [x] 5 张 quote 表 migration 通过。
- [x] QuoteService 单元测试覆盖项目、import、scene、BoM、archive/delete 和跨租户隔离。
- [x] 所有 p2-01 supply quote API 实现并通过 OpenAPI 校验。
- [x] BoM 行数量、价格、subtotal 均使用 `Decimal` 计算；数字字符串入口转换有测试覆盖。
- [x] BoM 行编辑、报价归档、报价删除均落 audit，事件名统一为 `quote.*` 前缀。
- [x] Quote 详情金额汇总基于快照字段，不依赖运行时 Material join。
- [x] pytest、ruff、OpenAPI 导出、api-client 生成、drift 检查全部通过。
