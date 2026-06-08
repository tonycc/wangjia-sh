# P2-02 SU Ingestion 实施计划

> **Agent 执行要求:** REQUIRED SUB-SKILL: 使用 `superpowers:subagent-driven-development`（推荐）或 `superpowers:executing-plans` 按任务逐项实施本计划。步骤使用 checkbox（`- [ ]`）跟踪状态。

状态: 已完成

**目标:** 实现 SU 插件推送入口，将 SU 侧项目、场景和 BoM payload 幂等写入 Quote 表，并完成批次管理、自动映射继承、SU 鉴权断言、限流和 `quote.ingested` Outbox 事件。

**前置依赖:** P2-01 Quote Domain Skeleton 完成并通过 OpenAPI / api-client / pytest；P0 `require_client_id`、`require_permission`、租户模块授权、JWT refresh/logout 已可用；P1 `platform_outbox` 和 Material 当前价能力已可用。

**架构:** 新增 SU 专用 router 与 adapter，`POST /api/v1/su/quotes` 只允许 `client_id='su-plugin'` 且具备 `quote:ingest` 的 tenant subject 调用。ingest 在一个数据库事务中完成 project upsert、旧批次 supersede、新批次创建、scene/bom 写入、映射继承和 outbox 写入。

**技术栈:** FastAPI、Pydantic、SQLAlchemy 2、Redis rate limit（如项目已有 Redis helper 则复用；固定窗口 key 必须原子设置过期时间）、pytest、OpenAPI。

**上游依据:** [主 spec §3 SU 插件接入](../specs/2026-06-05-supply-chain-extension-design.md#3-su-插件接入概念)、[主 spec §9.4 Phase 2](../specs/2026-06-05-supply-chain-extension-design.md#94-phase-2quote-域2-3-周)、[L3 ref §4.2 SU 推送接口](../specs/2026-06-05-supply-chain-extension-l3-reference.md#42-su-推送接口完整规格)、[L3 ref §4.3 SU 推送处理逻辑](../specs/2026-06-05-supply-chain-extension-l3-reference.md#43-su-推送处理逻辑事务内)。

---

## 范围

- 实现 `POST /api/v1/su/quotes`。
- 实现 SU payload Pydantic schema：`project`、`plugin_meta`、`scenes[]`、`bom[]`。
- 实现幂等：同 `(tenant_id, idempotency_key)` 返回已有 quote/import，不重复写入。
- 实现批次管理：新 import active，旧 import superseded，旧数据物理保留。
- 实现同项目二次推送自动继承相同 `material_tag` 的 SKU 映射快照。
- 写入 `platform_outbox(event_type='quote.ingested')`。
- 写入 ingest 成功/失败 audit。
- 实现 SU 会话/tenant 维度限流，默认 60/min/会话。

## 不做

- 不实现 supply-web 报价 UI，留给 p2-03。
- 不实现手工 SKU 映射 UI 或导出，留给 p2-04。
- 不实现 Outbox publisher 或 Analytics 消费，留给 P3。
- 不为 SU 插件新增独立用户类型；SU 仍是 `client_id='su-plugin'` 的客户端约束。

## 预计涉及文件

- `apps/api/app/domains/quote/su_schemas.py`
- `apps/api/app/domains/quote/su_adapter.py`
- `apps/api/app/domains/quote/rate_limit.py`
- `apps/api/app/domains/quote/service.py`
- `apps/api/app/domains/quote/router.py`
- `apps/api/app/domains/quote/errors.py`
- `apps/api/app/domains/outbox/service.py`
- `apps/api/app/domains/identity/dependencies.py`
- `apps/api/app/core/config.py`
- `apps/api/tests/api/test_su_quote_ingestion.py`
- `apps/api/tests/domains/quote/test_su_ingestion_service.py`
- `apps/api/tests/domains/quote/test_su_rate_limit.py`
- `packages/api-client/openapi.json`
- `packages/api-client/src/generated/schema.d.ts`

## API 清单

| 接口 | 作用 | 鉴权 |
| --- | --- | --- |
| `POST /api/v1/su/quotes` | SU 插件推送项目/场景/BoM，返回 quote/import/web_url | JWT + `client_id='su-plugin'` + `quote:ingest` + 租户模块 `supply_chain` 启用 |

## 数据与行为约束

- 五项 SU 鉴权断言必须都有失败用例：JWT 有效、`client_id='su-plugin'`、membership active、租户启用 `supply_chain`、具备 `quote:ingest`。
- `idempotency_key` 在同 tenant 内唯一；重复 key 返回已有 quote/import，HTTP 200。
- `project.code` 在同 tenant 内定位项目；同 code 二次推送更新项目基础信息但不删除旧 import。
- 新 import 写入前要读取上一批 active import 的 BoM 映射快照；同 `material_tag` 的新 BoM 行继承 `mapped_sku_id`、SKU/brand/price 快照字段。
- 映射继承只读取上一批 active import 的 mapped BoM；若同一 `material_tag` 在上一批中对应多个不同 `mapped_sku_id` 或不同价格快照，视为冲突并不继承，该 tag 的新 BoM 行保持未映射，同时在 ingest audit payload 中记录 `mapping_inherit_conflicts`。
- 新 payload 中不存在于上一批 mapped BoM 的 `material_tag` 保持未映射；不得按 surface、scene 名称或模糊文本推断 SKU。
- ingest 成功写 outbox：`quote.ingested` payload 包含 `quote_id`、`import_id`、`tenant_id`、`scene_count`、`bom_count`、`imported_by`。
- ingest 失败写 audit `quote.ingest`，`result='failed'` 且包含错误码。

## Payload 示例

```json
{
  "idempotency_key": "su-2026-06-05-abc123",
  "protocol_version": "v1",
  "project": {
    "code": "PRJ-2026-001",
    "name": "府系 A 栋样板间",
    "client_name": "保利地产",
    "address": "上海市浦东新区"
  },
  "plugin_meta": {
    "su_version": "2024",
    "plugin_version": "1.2.0"
  },
  "scenes": [
    {
      "code": "living-room",
      "name": "客厅",
      "area_m2": "35.2",
      "sort_order": 1,
      "bom": [
        { "surface": "floor", "material_tag": "瓷砖-800x800-A1", "quantity": "35.2", "unit": "m2" },
        { "surface": "wall", "material_tag": "乳胶漆-米白", "quantity": "78.5", "unit": "m2" }
      ]
    }
  ]
}
```

## 实施步骤

- [x] 1. 阅读 p2-01 的 quote models/service，确认 `QuoteImport`、`QuoteScene`、`BomItem` 字段和事务边界。
- [x] 2. 编写 `test_su_ingestion_service.py`：正常 ingest 创建 project/import/scenes/bom；重复 idempotency 返回同 import；二次推送 supersede 旧 import。
- [x] 3. 实现 `su_schemas.py` 与 `su_adapter.py`，将协议 payload 转成 service command，限制 `protocol_version='v1'`。
- [x] 4. 扩展 `QuoteService.ingest_su_payload()`，在单事务中完成 upsert、supersede、创建新批次、写 scene/bom、outbox。
- [x] 5. 编写映射继承测试：先手工构造旧 active import 的 mapped BoM，再 ingest 新 payload，相同 `material_tag` 自动继承快照，不同 tag 保持未映射；上一批同 tag 多 SKU/多价格快照冲突时不继承并记录冲突。
- [x] 6. 实现映射继承逻辑，继承字段包括 `mapped_sku_id`、`sku_code_snapshot`、`sku_name_snapshot`、`brand_name_snapshot`、`unit_price_snapshot`、`price_list_id_snapshot`。
- [x] 7. 编写 `test_su_quote_ingestion.py`，覆盖正常 200、幂等 200、payload 422、`WRONG_CLIENT`、`PERMISSION_DENIED`、`MODULE_DISABLED`、`AUTH_INVALID`。
- [x] 8. 实现 SU router：组合 `require_subject`、`require_client_id('su-plugin')`、`require_permission('quote:ingest')` 和租户模块启用检查。
- [x] 9. 编写限流测试：同 session 超过 60/min 返回 `429 RATE_LIMITED`，响应包含 `retry_after_seconds`；覆盖首次请求必须设置 TTL，测试用 `FakeRateLimitStore`，避免依赖真实 Redis。
- [x] 10. 实现 `quote/rate_limit.py`：`QuoteSuRateLimiter` 使用 Lua 脚本保证计数和 TTL 初始化原子完成。
- [x] 11. 接入 audit：成功 `quote.ingest` 落 `identity_audit_events`，`quote.ingested` outbox 同事务写入。
- [x] 12. 导出 OpenAPI，重新生成 api-client，运行 drift/typecheck。
- [x] 13. 运行 P2 后端定向 pytest (174 passed)、全量 pytest (635 passed)。
- [x] 14. 更新本 plan 状态与 checklist，提交 P2-02 完成基线。

## 验证方式

- [x] `cd apps/api && uv run pytest tests/domains/quote/test_su_ingestion_service.py tests/api/test_su_quote_ingestion.py tests/domains/quote/test_su_rate_limit.py`
- [x] `cd apps/api && uv run pytest tests/domains/quote tests/api/test_quote_routes.py tests/api/test_su_quote_ingestion.py`
- [x] `cd apps/api && uv run pytest`
- [x] `cd apps/api && uv run ruff check .`
- [x] `cd apps/api && uv run python scripts/export_openapi.py`
- [x] `npm --workspace packages/api-client run generate`
- [x] `npm --workspace packages/api-client run typecheck`
- [x] `npm run check:openapi-drift`
- [x] `git diff --check`

## 退出条件

- [x] `POST /api/v1/su/quotes` 正常流程、幂等、多批次自动继承映射、错误码全覆盖。
- [x] SU 插件鉴权 5 项断言每项都有失败用例。
- [x] 限流 60/min/会话 有自动化测试，Redis key TTL 初始化无 `INCR`/`EXPIRE` 崩溃窗口。
- [x] 映射继承对”同 tag 冲突”和”新 tag 未命中”有明确测试覆盖。
- [x] `quote.ingested` outbox 与业务表同事务写入成功。
- [x] ingest 成功和失败均落 audit。
- [x] pytest、ruff、OpenAPI 导出、api-client 生成、drift 检查全部通过。
