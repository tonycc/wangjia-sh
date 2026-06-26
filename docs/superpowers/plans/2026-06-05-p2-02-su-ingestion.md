# P2-02 SU Ingestion 实施计划（已废弃）

状态: 已废弃

本计划对应早期 SU v1 quote 推送方案，已被智能算量 v2 干净切换替代。旧方案的接口、payload、权限、领域模型和实施步骤不再作为任何后续设计或开发依据。

当前唯一有效的 SU 插件推送协议为:

- 接口: `POST /api/v1/su/quantities`
- 协议: `protocol_version=2`
- 权限: `quantity:ingest`
- 领域: `quantity`
- Payload schema: `apps/api/app/domains/quantity/su_schemas.py`

后续设计、实施计划和开发必须以以下文档为准:

- [智能算量 v2 设计](../specs/2026-06-21-intelligent-quantity-v2-design.md)
- [智能算量 v2 实施计划](2026-06-21-task-quantity-v2-intelligent-quantity-implementation-plan.md)

不得恢复或引用已删除的 SU v1 quote 推送格式。
