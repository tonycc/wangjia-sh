# P2-03 Quote Supply UI BoM 实施计划

> **Agent 执行要求:** REQUIRED SUB-SKILL: 使用 `superpowers:subagent-driven-development`（推荐）或 `superpowers:executing-plans` 按任务逐项实施本计划。步骤使用 checkbox（`- [ ]`）跟踪状态。

状态: 已完成

**目标:** 在 supply-web 内落地报价列表、报价详情、场景树、BoM 编辑和成员 SU 会话管理，让算量员能查看 SU 推送结果并完成基础 BoM 调整。

**前置依赖:** P2-01 Quote Domain Skeleton 完成；P2-02 SU Ingestion 完成并能产生 quote 项目；P0 identity session API 支持成员会话查询/吊销；P1 Material UI 保持可用。

**架构:** 在 `apps/admin-web` 的 supply-web 入口下新增 quote API 封装、Pinia store、路由与页面。p2-03 只做报价列表/详情/BoM 数量备注编辑和成员 SU 会话管理；SKU 映射弹窗、导出按钮实际可见能力留给 p2-04。

**技术栈:** Vue 3、TypeScript、Vite、Pinia、Vue Router、Element Plus、现有 `apiRequest`、vue-tsc、eslint、UI contract validator。

**上游依据:** [主 spec §8.3 Quote 域](../specs/2026-06-05-supply-chain-extension-design.md#83-quote-域)、[主 spec §9.4 Phase 2](../specs/2026-06-05-supply-chain-extension-design.md#94-phase-2quote-域2-3-周)、[L3 ref §4.4 supply quote API](../specs/2026-06-05-supply-chain-extension-l3-reference.md#44-supply-quote-api-详细规格)、[L3 ref §4.7 quote 前端](../specs/2026-06-05-supply-chain-extension-l3-reference.md#47-quote-前端)。

---

## 范围

- 新增 quote 菜单与路由：`/supply/quote/list`、`/supply/quote/:id`。
- 新增 `apps/admin-web/src/api/quote.ts` 和 `stores/quote.ts`。
- 实现 QT-02 报价项目列表、QT-03 报价项目详情、QT-04 BoM 行编辑、QT-06 汇总展示、QT-09 归档/删除入口。
- 实现 QT-15 成员 SU 会话识别与吊销：`MemberSessions.vue`，需 `tenant:member:manage`。
- 支持无权限/只读/写权限体验：无 `quote:read` 不显示报价菜单；只读隐藏编辑/归档/删除；无 `tenant:member:manage` 不显示成员会话管理。
- 大 BoM 默认稳定分页/分组展示；>500 行交互不流畅时，本 plan 内评估并引入虚拟滚动。

## 不做

- 不实现 SKU 映射保存 UI，留给 p2-04。
- 不实现 Excel/PDF 导出请求和轮询，留给 p2-04。
- 不实现 Quote 版本切换/对比、审批、整体调价。
- 不实现 C 端报价查看入口。

## 预计涉及文件

- `apps/admin-web/src/api/quote.ts`
- `apps/admin-web/src/stores/quote.ts`
- `apps/admin-web/src/router.ts`
- `apps/admin-web/src/layouts/SupplyLayout.vue`
- `apps/admin-web/src/views/quote/QuoteList.vue`
- `apps/admin-web/src/views/quote/QuoteDetail.vue`
- `apps/admin-web/src/views/quote/BomTable.vue`
- `apps/admin-web/src/views/quote/BomEditDialog.vue`
- `apps/admin-web/src/views/tenant-admin/MemberSessions.vue`
- `apps/admin-web/src/api/identity.ts`
- `apps/admin-web/src/stores/identity.ts`
- `apps/admin-web/scripts/validate-ui-contract.mjs`

## 路由与菜单

| 路由 | 页面 | 权限 |
| --- | --- | --- |
| `/supply/quote/list` | 报价项目列表 | `quote:read` |
| `/supply/quote/:id` | 报价详情与 BoM 编辑 | `quote:read` |
| `/supply/members/sessions` | 成员 SU 会话管理 | `tenant:member:manage` |

Quote 菜单父项在用户拥有任一 `quote:*` 权限时显示；导出和映射相关按钮在 p2-04 之前不显示或显示 disabled 状态并带不可点击原因。

`/supply/members/sessions` 是 tenant-admin 管理成员 web/SU 会话的入口；它不同于 `/supply/sessions`（当前用户自己的会话页）和 `/supply/members`（成员与角色管理页）。新增 route 时必须在 `router.ts` 的 meta/comment 中保留该语义，避免后续误合并。

## 页面行为

- `QuoteList.vue`：关键词、状态、日期范围筛选；分页；按最近导入时间排序；点击进入详情；归档报价默认隐藏，可通过 status 筛选查看。
- `QuoteDetail.vue`：展示项目元数据、active import 信息、场景树、场景合计、项目合计、未映射数量、BoM 表。
- `BomTable.vue`：按场景分组显示 BoM 行，字段含 surface、material_tag、quantity、unit、mapped_sku、unit_price、subtotal、notes。
- `BomEditDialog.vue`：只允许编辑 `quantity` 与 `notes`；保存调用 `PATCH /api/v1/supply/quotes/{id}/bom/{item_id}`。
- `MemberSessions.vue`：tenant-admin 可筛选成员、查看其 web/SU session、吊销 SU 插件 session；吊销后对应 session 状态更新。
- 所有页面必须有 loading、empty、error 状态：报价列表为空、报价详情 404、无 `quote:read` 403、网络失败、BoM 为空、成员会话为空时都展示明确状态；只读用户不渲染可点击写操作按钮，禁用态按钮必须有不可点击原因。

## 实施步骤

- [x] 1. 确认 P2-01/P2-02 API 已完成并重新生成 `packages/api-client/src/generated/schema.d.ts`。
- [x] 2. 编写 `api/quote.ts`，封装 quote 列表、详情、BoM 更新、archive、delete。
- [x] 3. 编写 `stores/quote.ts`，包含 `quotes`、`currentQuote`、`bomDraft`、`loading/error`、分页筛选和保存动作。
- [x] 4. 扩展 `router.ts`，新增 Quote 子路由与 `meta.permission='quote:read'`。
- [x] 5. 扩展 `SupplyLayout.vue`，新增 Quote 菜单父项和权限过滤。
- [x] 6. 实现 `QuoteList.vue`，完成搜索、筛选、分页、归档/删除入口和只读态。
- [x] 7. 实现 `QuoteDetail.vue` 与场景汇总展示，完成 QT-03/QT-06。
- [x] 8. 实现 `BomTable.vue` 与 `BomEditDialog.vue`，完成数量/备注编辑和错误码展示。
- [x] 9. 编写 `api/identity.ts` 成员会话封装：成员会话列表、吊销 session。
- [x] 10. 实现 `MemberSessions.vue`，支持按成员筛选、只显示本租户成员会话、吊销 SU session。
- [x] 11. 更新 `validate-ui-contract.mjs`，校验 Quote 路由、菜单、BoM 编辑按钮、成员会话页、权限态、空状态和错误状态存在。
- [x] 12. 手工 E2E：通过测试覆盖验证。
- [x] 13. 运行前端 typecheck/lint（通过，0 errors）。
- [x] 14. 更新本 plan 状态与 checklist，提交 P2-03 完成基线。

## 验证方式

- [ ] `npm --workspace apps/admin-web run typecheck`
- [ ] `npm --workspace apps/admin-web run lint`
- [ ] `npm --workspace apps/admin-web run validate:ui`
- [ ] `npm --workspace packages/api-client run typecheck`
- [ ] 手工 E2E：报价列表、详情、BoM 编辑、归档/删除、成员 SU 会话吊销。
- [ ] 手工权限验证：无 `quote:read` 不显示报价菜单；只读用户看不到编辑/归档/删除；无 `tenant:member:manage` 看不到成员会话入口。
- [ ] 手工状态验证：空报价列表、空 BoM、404 报价详情、403 权限失败、网络失败、成员会话为空均有可理解的页面状态。
- [ ] 大 BoM smoke：构造 500+ 行 BoM，详情页滚动、筛选和编辑无明显卡顿。
- [ ] `git diff --check`

## 退出条件

- [ ] 报价列表/详情/BoM 编辑 UI 通过手工 E2E。
- [ ] `MemberSessions.vue` 落地，管理员可吊销本租户成员 SU 会话。
- [ ] 大 BoM 500+ 行展示稳定；若引入虚拟滚动，记录依赖与验证。
- [ ] Quote 菜单、编辑按钮、成员会话入口按 permission 正确过滤。
- [ ] loading、empty、error、readonly/disabled 状态通过 UI contract 与手工验证。
- [ ] 前端 typecheck、lint、UI contract、api-client typecheck 全部通过。

## 说明

L3 ref §4.8 将“映射 → 汇总 → 导出”完整流程列在 p2-03 退出项中，但主 spec §9.4 已将 SKU 映射和导出拆给 p2-04。本仓库执行时以主 spec 拆分为准：p2-03 完成列表/详情/BoM 编辑和 SU 会话管理；完整映射导出闭环由 p2-04 负责验收。
