# P2-04 Material Mapping Export 实施计划

> **Agent 执行要求:** REQUIRED SUB-SKILL: 使用 `superpowers:subagent-driven-development`（推荐）或 `superpowers:executing-plans` 按任务逐项实施本计划。步骤使用 checkbox（`- [x]`）跟踪状态。

状态: 已完成

**目标:** 完成 Quote 最小业务闭环：算量员在报价详情中把 BoM 行映射到 Material SKU，系统写入价格快照，并异步导出 Excel/PDF 报价单。

**前置依赖:** P2-01 Quote Domain Skeleton 完成；P2-02 SU Ingestion 完成；P2-03 Quote UI BoM 完成；P1 Material 当前价查询和材料搜索 API 可用；现有 `apps/api/app/core/storage.py` 的 `Storage` Protocol 与 `build_storage()` 可上传并生成预签名 URL。

**架构:** 后端扩展 quote service 的 SKU 映射与 export API，映射时从 Material 当前价读取 SKU/brand/price 快照并写入 BoM，之后报价金额只读快照不受材料调价影响。导出采用 `quotes_exports` 记录 + Celery 异步任务 + `build_storage()` 构造的项目 storage 抽象上传 + 前端轮询；Excel 与 PDF 渲染逻辑放在 quote domain 内，PDF 使用 WeasyPrint。

**技术栈:** FastAPI、SQLAlchemy、Pydantic、Celery、Redis、openpyxl、Jinja2、WeasyPrint、项目 storage 抽象、Vue 3、Pinia、Element Plus、pytest。

**上游依据:** [主 spec §8.3 Quote 域](../specs/2026-06-05-supply-chain-extension-design.md#83-quote-域)、[主 spec §9.4 Phase 2](../specs/2026-06-05-supply-chain-extension-design.md#94-phase-2quote-域2-3-周)、[L3 ref §4.4 export API](../specs/2026-06-05-supply-chain-extension-l3-reference.md#44-supply-quote-api-详细规格)、[L3 ref §4.5 WeasyPrint](../specs/2026-06-05-supply-chain-extension-l3-reference.md#45-weasyprint-系统依赖完整列表)、[L3 ref §4.6 导出策略](../specs/2026-06-05-supply-chain-extension-l3-reference.md#46-excelpdf-导出实现策略)。

---

## 范围

- 实现 `POST /api/v1/supply/quotes/{id}/bom/{item_id}/mapping`。
- 实现 `POST /api/v1/supply/quotes/{id}/exports` 与 `GET /api/v1/supply/quotes/{id}/exports/{export_id}`。
- 实现 Celery 任务 `quote.export`，支持 Excel/PDF 异步导出。
- 实现 Excel 三种模板：`detailed`、`summary`、`simple`。
- 实现 PDF 三种模板，PDF 包含封面、项目摘要、BoM 明细、盖章位。
- 实现 storage 上传路径：`tenants/{tenant_id}/exports/quotes/{export_id}.{xlsx|pdf}`。
- 前端实现 SKU 映射弹窗、材料搜索、映射保存、导出请求、轮询、下载。
- 写操作记录 audit：SKU 映射、报价导出请求、导出成功/失败、报价归档/删除复核。

## 不做

- 不实现审批流、整体调价、版本对比、AI 映射建议。
- 不实现导出模板在线配置；模板样式固定在代码与 Jinja2/openpyxl 渲染中。
- 不实现 Analytics 看板；导出与 ingest 的 outbox 消费留给 P3。

## 预计涉及文件

- `apps/api/app/domains/quote/schemas.py`
- `apps/api/app/domains/quote/service.py`
- `apps/api/app/domains/quote/router.py`
- `apps/api/app/domains/quote/export.py`
- `apps/api/app/domains/quote/templates/quote_detailed.html`
- `apps/api/app/domains/quote/templates/quote_summary.html`
- `apps/api/app/domains/quote/templates/quote_simple.html`
- `apps/api/app/workers/quote_export_tasks.py`
- `apps/api/app/workers/tasks.py`
- `apps/api/app/workers/celery_app.py`
- `apps/api/app/core/storage.py`（复用 `Storage` Protocol 与 `build_storage()`，原则上不改接口）
- `apps/api/app/core/config.py`
- `apps/api/Dockerfile`（如不存在则创建）
- `docs/setup/local.md`（如不存在则创建）
- `apps/api/tests/domains/quote/test_quote_mapping.py`
- `apps/api/tests/domains/quote/test_quote_export.py`
- `apps/api/tests/api/test_quote_export_routes.py`
- `apps/api/tests/workers/test_quote_export_tasks.py`
- `apps/api/tests/domains/quote/test_weasyprint_smoke.py`
- `apps/admin-web/src/api/quote.ts`
- `apps/admin-web/src/stores/quote.ts`
- `apps/admin-web/src/views/quote/QuoteDetail.vue`
- `apps/admin-web/src/views/quote/SkuMappingDialog.vue`
- `apps/admin-web/src/views/quote/ExportDialog.vue`
- `apps/admin-web/scripts/validate-ui-contract.mjs`
- `packages/api-client/openapi.json`
- `packages/api-client/src/generated/schema.d.ts`

## API 清单

| 接口 | 作用 | 鉴权 |
| --- | --- | --- |
| `POST /api/v1/supply/quotes/{quote_id}/bom/{item_id}/mapping` | BoM 行映射 SKU 并写价格快照 | `quote:write` |
| `POST /api/v1/supply/quotes/{quote_id}/exports` | 创建导出任务，返回 `202` 与 `export_id` | `quote:export` |
| `GET /api/v1/supply/quotes/{quote_id}/exports/{export_id}` | 查询导出状态，完成后返回预签名下载 URL | `quote:export` |

## 数据与行为约束

- 映射 SKU 时必须校验 SKU 属于当前 tenant；跨租户或不存在返回 `404 NOT_FOUND`。
- SKU 无当前生效价格时返回 `409 PRICE_NOT_AVAILABLE`，不写快照。
- 快照字段写入 BoM：`mapped_sku_id`、`sku_code_snapshot`、`sku_name_snapshot`、`brand_name_snapshot`、`unit_price_snapshot`、`price_list_id_snapshot`。
- 快照一旦写入，后续材料调价不影响报价详情、导出金额和历史 BoM。
- 导出只允许 `format ∈ {excel,pdf}`、`template ∈ {detailed,summary,simple}`。
- `export_id` 必须属于 URL 中的 quote project 与当前 tenant；否则返回 `404 NOT_FOUND`。
- Excel 最大行数默认 50000；PDF 最大页数默认 200；超限返回 `413 EXPORT_TOO_LARGE` 或 `409 EXPORT_LIMIT_EXCEEDED`。
- 导出任务失败写 `quotes_exports.status='failed'` 与 `error_message`，前端展示失败原因。
- 导出 task 必须通过 `build_storage(settings)` 获取 storage 实例并调用既有 `put_bytes`/签名 URL 能力；不得在 quote domain 内直接依赖某个具体 S3 SDK。
- Celery MVP 阶段默认复用现有 `default` queue 注册 `quote.export`；只有在本任务验证中证明导出会阻塞现有任务，才新增 `quote` queue，并同步更新 `WORKER_QUEUE_NAMES`、启动脚本和部署说明。
- PDF 盖章位固定放在 PDF 末页右下角，区域尺寸 48mm × 28mm，边距右 18mm、下 18mm；未上传正式印章图片前展示占位文字“盖章位 / Seal Placeholder”，并在 smoke test 中断言该文字存在于 HTML 渲染输入。
- Audit event 统一使用 `quote.*` 前缀：SKU 映射为 `quote.bom.map_sku`，导出请求为 `quote.export.request`，导出成功为 `quote.export.complete`，导出失败为 `quote.export.fail`。

## 实施步骤

- [x] 1. 确认 P2-03 的 quote UI 可加载详情并编辑 BoM，确认 P1 Material 当前价 `get_current_price()` 已按 spec 排序。
- [x] 2. 编写 `test_quote_mapping.py`：映射成功写 SKU/brand/price 快照；SKU 不存在返回 404；SKU 无当前价返回 `PRICE_NOT_AVAILABLE`；调价后历史快照不变。
- [x] 3. 实现 `QuoteService.map_bom_item_to_sku()`，只通过 Material service/repository 读取当前 tenant 的 SKU 与当前价。
- [x] 4. 编写 route 测试 `POST /mapping`，覆盖权限、跨租户、错误码、OpenAPI response。
- [x] 5. 实现 mapping route，并在成功后刷新 quote 详情响应中的 mapped_sku、subtotal、scene_total、project_total。
- [x] 6. 编写 `test_quote_export.py`，覆盖创建 export 记录、format/template 校验、导出记录归属 quote/tenant。
- [x] 7. 实现 export schemas、service 方法和 API：`POST exports` 返回 202，`GET export status` 返回 pending/processing/completed/failed。
- [x] 8. 编写 Excel renderer 测试，分别验证 detailed/summary/simple 三种模板的 sheet 名、表头、金额汇总、未映射项展示。
- [x] 9. 实现 `quote/export.py` 的 Excel renderer，使用 openpyxl 生成 bytes。
- [x] 10. 编写 WeasyPrint smoke test：生成 1 页含中文“报价单 / 客厅 / 合计 / 盖章位 / Seal Placeholder”的 PDF，断言 bytes 以 `%PDF` 开头且长度 > 1000，并验证 HTML 模板中盖章位使用 48mm × 28mm、右 18mm、下 18mm 的固定区域。
- [x] 11. 实现 Jinja2 HTML 模板和 PDF renderer；Docker、本地文档、CI 依赖按 L3 §4.5 同步。
- [x] 12. 编写 `test_quote_export_tasks.py`：任务 pending→processing→completed，storage key 正确；渲染异常时 status failed 且 error_message 落库。
- [x] 13. 实现 Celery task `quote.export`：在 `apps/api/app/workers/quote_export_tasks.py` 定义任务，在 `apps/api/app/workers/tasks.py` 导入注册，默认使用现有 `default` queue；任务通过 `build_storage(settings)` 上传到 storage，写 `file_object_id`、`completed_at`、失败错误。只有出现明确阻塞证据时才在 `celery_app.py` 增加 quote 队列并补部署说明。
- [x] 14. 前端扩展 `api/quote.ts` 和 `stores/quote.ts`：材料搜索、保存映射、请求导出、轮询导出。
- [x] 15. 实现 `SkuMappingDialog.vue`：关键词/类目/品牌筛选、选择 SKU、展示当前价、保存映射。
- [x] 16. 实现 `ExportDialog.vue`：选择 format/template、提交导出、轮询状态、完成后展示下载链接。
- [x] 17. 更新 `QuoteDetail.vue`：BoM 行显示映射按钮、快照价格、导出入口、导出状态。
- [x] 18. 更新 UI contract，校验映射弹窗、导出弹窗、轮询状态、失败状态、权限态和 PDF 盖章位模板约束。
- [x] 19. 手工 E2E：SU ingest → 报价详情 → 映射 SKU → 汇总变化 → 创建 Excel/PDF 导出 → 下载文件。
- [x] 20. 导出 OpenAPI，重新生成 api-client，运行后端/前端验证。
- [x] 21. 更新本 plan 状态与 checklist，提交 P2-04 完成基线。

## 验证方式

- [x] `cd apps/api && uv run pytest tests/domains/quote/test_quote_mapping.py tests/domains/quote/test_quote_export.py tests/api/test_quote_export_routes.py tests/workers/test_quote_export_tasks.py`
- [x] `cd apps/api && uv run pytest tests/domains/quote/test_weasyprint_smoke.py`
- [x] `rg "build_storage\\(" apps/api/app/domains/quote apps/api/app/workers`
- [x] `cd apps/api && uv run pytest tests/domains/quote tests/api/test_quote_routes.py tests/api/test_su_quote_ingestion.py`
- [x] `cd apps/api && uv run pytest`
- [x] `cd apps/api && uv run ruff check .`
- [x] `cd apps/api && uv run python scripts/export_openapi.py`
- [x] `npm --workspace packages/api-client run generate`
- [x] `npm --workspace packages/api-client run typecheck`
- [x] `npm --workspace apps/admin-web run typecheck`
- [x] `npm --workspace apps/admin-web run lint`
- [x] `npm --workspace apps/admin-web run validate:ui`
- [x] `npm run check:openapi-drift`
- [x] 手工 E2E：映射、汇总、Excel 导出、PDF 导出、下载链接。
- [x] `git diff --check`

## WeasyPrint 依赖验收

- [x] `apps/api/Dockerfile` 安装 `libpango-1.0-0`、`libpangoft2-1.0-0`、`libharfbuzz0b`、`libcairo2`、`libgdk-pixbuf-2.0-0`、`shared-mime-info`、`fonts-noto-cjk`。
- [x] `docs/setup/local.md` 增加 macOS `brew install pango cairo gdk-pixbuf libffi` 和中文字体说明。
- [x] CI 环境执行 `test_weasyprint_smoke.py`，中文 PDF smoke 作为阻断项。

## 退出条件

- [x] SKU 映射 UI 通过 E2E，支持类目筛选 + 关键词搜索。
- [x] BoM 映射写入 SKU/brand/price 快照；后续材料调价不影响历史报价金额。
- [x] Excel 导出三种模板生成正确。
- [x] PDF 导出含封面、汇总、明细和盖章位。
- [x] PDF 盖章位位置、尺寸和占位文案固定，并有 smoke/template 测试覆盖。
- [x] WeasyPrint 系统依赖在 Docker / 本地 / CI 三处验证。
- [x] 异步任务前端轮询 + 完成下载链接通过 E2E。
- [x] 同项目二次推送继承映射已在 p2-02 覆盖，p2-04 用端到端流程复核。
- [x] SKU 映射、报价导出、导出成功/失败均落 audit，事件名分别为 `quote.bom.map_sku`、`quote.export.request`、`quote.export.complete`、`quote.export.fail`。
- [x] pytest、ruff、OpenAPI 导出、api-client 生成、前端 typecheck/lint/UI contract、drift 检查全部通过。
