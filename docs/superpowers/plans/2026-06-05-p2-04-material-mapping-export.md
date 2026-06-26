# P2-04 Material Mapping Export 实施计划（已废弃）

状态: 已废弃

本计划对应早期 quote 域 SKU 映射与 Excel/PDF 导出方案，已被智能算量 v2 的运营版本 SKU 匹配、价格快照与异步导出干净切换替代。旧方案的映射接口、导出 worker 和模板实现不再作为任何后续设计或开发依据。

当前唯一有效的算量匹配与导出能力为:

- 领域: `quantity`（运营版本 SKU 匹配、价格快照、`quantities_exports` 异步导出）
- 权限: `quantity:write`、`quantity:price:read`、`quantity:export`
- 接口: `/api/v1/supply/quantities*`（部品更新、导出创建与查询）
- 导出: 含价/不含价 Excel 与 PDF，价格字段按 `quantity:price:read` 字段级脱敏

后续设计、实施计划和开发必须以以下文档为准:

- [智能算量 v2 设计](../specs/2026-06-21-intelligent-quantity-v2-design.md)
- [智能算量 v2 实施计划](2026-06-21-task-quantity-v2-intelligent-quantity-implementation-plan.md)

不得恢复或引用已删除的 quote 导出 worker 与旧模板。
