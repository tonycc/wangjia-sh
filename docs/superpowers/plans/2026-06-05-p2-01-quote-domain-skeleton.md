# P2-01 Quote Domain Skeleton 实施计划（已废弃）

状态: 已废弃

本计划对应早期 quote 后端领域骨架方案（报价项目、导入批次、场景、BoM、导出记录 5 张表），已被智能算量 v2 干净切换替代。旧方案的领域模型、表结构、权限和实施步骤不再作为任何后续设计或开发依据。

当前唯一有效的算量后端领域为:

- 领域: `quantity`
- 表: `quantities_*`（算量单、模型版本、组件、面、部品、运营版本、材料快照、导出、同步失败）
- 权限: `quantity:ingest/read/write/price:read/export`
- 接口: `POST /api/v1/su/quantities`、`/api/v1/supply/quantities*`

后续设计、实施计划和开发必须以以下文档为准:

- [智能算量 v2 设计](../specs/2026-06-21-intelligent-quantity-v2-design.md)
- [智能算量 v2 实施计划](2026-06-21-task-quantity-v2-intelligent-quantity-implementation-plan.md)

不得恢复或引用已删除的 quote 领域表与服务。
