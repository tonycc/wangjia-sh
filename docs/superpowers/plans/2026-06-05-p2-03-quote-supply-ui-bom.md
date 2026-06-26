# P2-03 Quote Supply UI BoM 实施计划（已废弃）

状态: 已废弃

本计划对应早期 supply-web 报价列表/详情/BoM 编辑 UI 方案，已被智能算量 v2 管理端 UI 干净切换替代。旧方案的页面、路由、store 和实施步骤不再作为任何后续设计或开发依据。

当前唯一有效的算量管理端入口为:

- 路由: `/supply/quantities`（列表）、`/supply/quantities/:id`（详情）及版本/导出子页
- 权限: `quantity:read`
- Store: `apps/admin-web/src/stores/quantity.ts`
- API: `apps/admin-web/src/api/quantity.ts`

后续设计、实施计划和开发必须以以下文档为准:

- [智能算量 v2 设计](../specs/2026-06-21-intelligent-quantity-v2-design.md)
- [智能算量 v2 实施计划](2026-06-21-task-quantity-v2-intelligent-quantity-implementation-plan.md)

不得恢复或引用已删除的报价管理 UI 与 quote store。
