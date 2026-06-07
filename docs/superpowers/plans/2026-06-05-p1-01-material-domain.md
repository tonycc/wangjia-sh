# P1-01 Material Domain 实施计划

> **Agent 执行要求:** REQUIRED SUB-SKILL: 使用 `superpowers:subagent-driven-development`（推荐）或 `superpowers:executing-plans` 按任务逐项实施本计划。步骤使用 checkbox（`- [ ]`）跟踪状态。

状态: 已完成

**目标:** 建立供应链 Material 后端最小闭环，支持类目、品牌、产品、SKU、价格表与当前生效价查询，为 P1 UI 和 P2 报价 SKU 映射提供稳定 API。

**架构:** 新增 `material` domain，所有业务表使用 P0 的 `TenantScopedBase` 与统一 IAM dependency。Material 写操作记录 identity audit，价格表发布时预埋 `platform_outbox` 事件表与写入服务，publisher 留给 P3。

**技术栈:** FastAPI、Pydantic、SQLAlchemy 2、Alembic、PostgreSQL、pytest、ruff、OpenAPI、openapi-typescript。

**上游依据:** [主 spec §8.2 Material 域](../specs/2026-06-05-supply-chain-extension-design.md#82-material-域)、[主 spec §9.3 Phase 1](../specs/2026-06-05-supply-chain-extension-design.md#93-phase-1material-域1-2-周)、[L3 ref §3 Phase 1 Material](../specs/2026-06-05-supply-chain-extension-l3-reference.md#3-phase-1-l3material)、[L3 ref §5.2 platform_outbox](../specs/2026-06-05-supply-chain-extension-l3-reference.md#52-platform_outbox-完整-schemascopecross-cutting)。

---

## 范围

- 新增 6 张 Material 主线表：`materials_categories`、`materials_brands`、`materials_products`、`materials_skus`、`materials_price_lists`、`materials_price_list_items`。
- 新增 `platform_outbox` 表完整 schema，本期只负责同事务写入，不实现 publisher worker。
- 实现 Material 浏览、搜索、详情、类目/品牌/产品/SKU CRUD、价格表 CRUD、publish、archive。
- 接入 P0 IAM：读接口需要 `material:read`，Material 写接口需要 `material:write`，价格表写接口需要 `material:price:write`。
- 写操作记录 identity audit：类目/品牌/产品/SKU CRUD、产品上架/下架、价格表创建/修改/发布/归档。
- 搜索默认使用 PostgreSQL `ILIKE` + 基础索引 + 分页，本期不默认启用 `pg_trgm`；若 1000+ SKU 压测不达标，再通过同 plan 补充 `pg_trgm` migration。

## 不做

- 不实现 MT-11 批量导入。
- 不实现 MT-13 图片上传、品牌 Logo 上传或 `materials_media_assets`。
- 不实现调价审批流。
- 不实现 Outbox publisher、analytics 消费或失败事件管理。
- 不实现 C 端材料浏览入口。

## 预计涉及文件

- `apps/api/app/domains/material/__init__.py`
- `apps/api/app/domains/material/models.py`
- `apps/api/app/domains/material/schemas.py`
- `apps/api/app/domains/material/service.py`
- `apps/api/app/domains/material/router.py`
- `apps/api/app/domains/material/errors.py`
- `apps/api/app/domains/outbox/__init__.py`
- `apps/api/app/domains/outbox/models.py`
- `apps/api/app/domains/outbox/service.py`
- `apps/api/app/db/models.py`
- `apps/api/app/main.py`
- `apps/api/app/db/migrations/versions/<revision>_add_material_domain_tables.py`
- `apps/api/tests/domains/material/test_material_models.py`
- `apps/api/tests/domains/material/test_material_service.py`
- `apps/api/tests/api/test_material_routes.py`
- `apps/api/tests/domains/outbox/test_outbox_models.py`
- `apps/api/tests/api/test_openapi_contract.py`
- `packages/api-client/openapi.json`
- `packages/api-client/src/generated/schema.d.ts`

## API 清单

| 接口 | 作用 | 鉴权 |
| --- | --- | --- |
| `GET /api/v1/supply/materials` | SKU 列表/搜索/筛选/当前价 | `material:read` |
| `GET /api/v1/supply/materials/{sku_id}` | SKU 详情 | `material:read` |
| `GET /api/v1/supply/materials/categories` | 类目树/列表 | `material:read` |
| `POST /api/v1/supply/materials/categories` | 创建类目 | `material:write` |
| `PATCH /api/v1/supply/materials/categories/{category_id}` | 修改类目 | `material:write` |
| `DELETE /api/v1/supply/materials/categories/{category_id}` | 软删类目 | `material:write` |
| `GET /api/v1/supply/materials/brands` | 品牌列表 | `material:read` |
| `POST /api/v1/supply/materials/brands` | 创建品牌 | `material:write` |
| `PATCH /api/v1/supply/materials/brands/{brand_id}` | 修改品牌 | `material:write` |
| `DELETE /api/v1/supply/materials/brands/{brand_id}` | 软删品牌 | `material:write` |
| `GET /api/v1/supply/materials/products` | 产品列表 | `material:read` |
| `POST /api/v1/supply/materials/products` | 创建产品 | `material:write` |
| `PATCH /api/v1/supply/materials/products/{product_id}` | 修改产品/上下架 | `material:write` |
| `DELETE /api/v1/supply/materials/products/{product_id}` | 软删产品，active SKU 时返回 `409 MATERIAL_IN_USE` | `material:write` |
| `GET /api/v1/supply/materials/skus` | SKU 管理列表 | `material:read` |
| `POST /api/v1/supply/materials/skus` | 创建 SKU | `material:write` |
| `PATCH /api/v1/supply/materials/skus/{sku_id}` | 修改 SKU/状态 | `material:write` |
| `DELETE /api/v1/supply/materials/skus/{sku_id}` | 软删或 discontinued | `material:write` |
| `GET /api/v1/supply/price-lists` | 价格表列表 | `material:read` |
| `GET /api/v1/supply/price-lists/{price_list_id}` | 价格表详情 | `material:read` |
| `POST /api/v1/supply/price-lists` | 创建 draft 价格表与 items | `material:price:write` |
| `PATCH /api/v1/supply/price-lists/{price_list_id}` | 修改 draft 价格表与 items | `material:price:write` |
| `POST /api/v1/supply/price-lists/{price_list_id}/publish` | 发布价格表 | `material:price:write` |
| `POST /api/v1/supply/price-lists/{price_list_id}/archive` | 归档价格表 | `material:price:write` |

## 数据与行为约束

- 所有 Material 表均为 tenant scope，service/repository 必须用 `subject.tenant_id` 过滤。
- 所有跨表引用必须校验同 tenant：product → category/brand、sku → product、price item → price list/sku。
- 跨租户引用统一返回 `404 NOT_FOUND`，不暴露其他租户资源存在性。
- `code` 在同 tenant 内唯一；冲突返回 `409 CODE_EXISTS`。
- 价格表只有 `draft` 可修改；非 draft 修改返回 `409 PRICE_LIST_NOT_DRAFT`。
- 当前价规则：命中 `published` 且在有效期内的价格表；多张命中时选 `effective_from` 最新，再选 `created_at` 最新。
- `publish` 允许时间段重叠，但必须记录 audit，并写入 `platform_outbox(event_type='material.price_list_published')`。
- 搜索接口强制分页：`page>=1`，`page_size` 默认 20，最大 100；关键词只匹配白名单字段。

## 实施步骤

- [ ] 1. 阅读 P0 identity 基类、dependency、audit service、router 注册和 migration 命名方式；阅读 L3 ref §3.1 确认 6 张 Material 表和 `platform_outbox` 的完整字段定义，作为步骤 2-4 的输入。
- [ ] 2. 编写 `test_material_models.py` 覆盖 6 张表字段、唯一约束、tenant_id、FK 和状态默认值。
- [ ] 3. 实现 `material/models.py` 与 `outbox/models.py`，并在 `app/db/models.py` 注册。
- [ ] 4. 新增 Alembic migration，包含 6 张 Material 表和 `platform_outbox` 完整 schema。
- [ ] 5. 编写 service 测试：类目树、品牌 CRUD、产品跨租户 FK、SKU CRUD、价格表当前价、非 draft 修改拒绝、产品 active SKU 删除拒绝。
- [ ] 6. 实现 `material/service.py`，统一接收 `CurrentSubject`，所有查询强制 tenant 过滤。
- [ ] 7. 编写 route 测试：读权限、写权限、价格权限、分页上限、错误码、OpenAPI path 暴露。
- [ ] 8. 实现 `material/schemas.py`、`material/errors.py` 与 `material/router.py`，并在 `app/main.py` 注册 router。
- [ ] 9. 接入 audit：所有写操作调用 `IdentityAuditService.record`，记录 entity、operation、before/after 或 payload diff。
- [ ] 10. 接入 Outbox：价格表 publish 在同一事务写入 `platform_outbox`，异常时业务写入与 outbox 一起 rollback。
- [ ] 11. 导出 OpenAPI，重新生成 `packages/api-client` 类型，运行 drift/typecheck。
- [ ] 12. 运行性能 smoke：seed 1000+ SKU，搜索 P95 < 200ms；若不达标，在本 plan 内补 `pg_trgm` extension + GIN index migration。
- [ ] 13. 更新本 plan 状态与 checklist，提交 P1-01 完成基线。

## 验证方式

- [ ] `cd apps/api && uv run alembic upgrade head`
- [ ] `cd apps/api && uv run pytest tests/domains/material tests/api/test_material_routes.py tests/domains/outbox`
- [ ] `cd apps/api && uv run pytest tests/domains/identity tests/api tests/domains tests/db tests/core tests/test_health.py`
- [ ] `cd apps/api && uv run ruff check .`
- [ ] `cd apps/api && uv run python scripts/export_openapi.py`
- [ ] `npm --workspace packages/api-client run generate`
- [ ] `npm --workspace packages/api-client run typecheck`
- [ ] `npm --workspace packages/shared-contracts run typecheck`
- [ ] `npm run check:openapi-drift`
- [ ] `git diff --check`

## 退出条件

- [ ] 6 张 Material 表和 `platform_outbox` migration 通过。
- [ ] 所有 `/api/v1/supply/materials/*` 与 `/api/v1/supply/price-lists*` 接口实现并通过 OpenAPI 校验。
- [ ] 搜索接口在 1000+ SKU 数据下 P95 < 200ms；若启用 `pg_trgm`，记录 migration 与验证结果。
- [ ] 价格表 CRUD 支持多版本；查询接口正确返回当前生效价。
- [ ] 类目树 CRUD 支持多级嵌套与 `sort_order`。
- [ ] 类目/品牌/产品/SKU CRUD、产品上架/下架、价格表与价格项 CRUD、价格表发布/归档均落 audit。
- [ ] 价格表 publish 同事务写入 `platform_outbox`，publisher 不在本期实现。
- [ ] pytest、ruff、OpenAPI 导出、api-client 生成、drift 检查全部通过。
