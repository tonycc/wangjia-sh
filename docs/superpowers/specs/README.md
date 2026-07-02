# Superpowers 规格文档索引

## 当前权威规格

- [AI 装修渲染平台需求文档](2026-05-02-ai-interior-platform-requirements.md)
- [AI 装修渲染平台产品设计文档](2026-05-02-ai-interior-platform-product-design.md)
- [AI 装修渲染平台设计文档](2026-05-02-ai-interior-platform-design.md)
- [AI 装修渲染平台技术架构及选型文档](2026-05-02-ai-interior-platform-technical-architecture.md)
- [供应链能力扩展设计文档](2026-06-05-supply-chain-extension-design.md) — **v3.0**（L1+L2 主 spec）
- [供应链能力扩展 L3 详细设计参考](2026-06-05-supply-chain-extension-l3-reference.md) — **v3.0**（配套主 spec）
- [智能算量 v2 设计](2026-06-21-intelligent-quantity-v2-design.md) — 取代旧 quote 域与 SU v1 协议，无兼容入口
- [AI 模型配置中心设计](2026-06-30-ai-model-registry-design.md) — AI 模型注册中心、租户默认模型与渲染协议工厂的权威设计说明
- [轻量应用服务器规范化生产部署设计](2026-07-02-lighthouse-production-deployment-design.md) — 单机生产加固、不可变镜像发布、显式迁移、异机备份与托管服务演进边界

## 当前实施计划入口

供应链扩展 Phase 0–2 已落地；以下为各阶段实施计划：

- [AI 装修渲染平台 MVP 实施计划](../plans/2026-05-02-ai-interior-platform-mvp-implementation-plan.md)
- [DEPLOY-001 轻量应用服务器规范化生产部署实施计划](../plans/2026-07-02-task-deploy-001-lighthouse-production-deployment-implementation-plan.md)
- [AI-001 AI 模型配置中心实施计划](../plans/2026-06-30-task-ai-001-ai-model-registry-implementation-plan.md)
- [供应链 P0-01 身份基础实施计划](../plans/2026-06-05-p0-01-identity-foundation.md)
- [供应链 P0-02 认证 Token 与权限实施计划](../plans/2026-06-05-p0-02-auth-token-permission.md)
- [供应链 P0-03 供应链认证 UI 外壳实施计划](../plans/2026-06-05-p0-03-supply-auth-ui-shell.md)
- [供应链 P0-04 租户角色管理 UI 实施计划](../plans/2026-06-05-p0-04-tenant-role-management-ui.md)
- [供应链 P1-01 物料域实施计划](../plans/2026-06-05-p1-01-material-domain.md)
- [供应链 P1-02 物料供应 UI 实施计划](../plans/2026-06-05-p1-02-material-supply-ui.md)
- [智能算量 v2 实施计划](../plans/2026-06-21-task-quantity-v2-intelligent-quantity-implementation-plan.md) — 取代下列 P2 报价计划

以下 P2 报价计划已废弃，仅作历史记录，不再作为开发依据（被智能算量 v2 干净切换取代）：

- ~~[供应链 P2-01 报价域骨架实施计划](../plans/2026-06-05-p2-01-quote-domain-skeleton.md)~~ — 已废弃
- ~~[供应链 P2-02 SU 接入实施计划](../plans/2026-06-05-p2-02-su-ingestion.md)~~ — 已废弃
- ~~[供应链 P2-03 报价 BOM UI 实施计划](../plans/2026-06-05-p2-03-quote-supply-ui-bom.md)~~ — 已废弃
- ~~[供应链 P2-04 物料映射与报价导出实施计划](../plans/2026-06-05-p2-04-material-mapping-export.md)~~ — 已废弃

## 文档关系

- 2026-05-02 系列文档是当前 AI 装修渲染平台的基础规格，覆盖 MVP 主链路、产品范围、技术架构与演进约束。
- 2026-06-05 供应链扩展由 **2 份配套文档** 组成（必须保持同版本）：
  - **主 spec**（`-design.md`）：L1 战略 + L2 架构 + 不变量，版本权威 v3.0
  - **L3 reference**（`-l3-reference.md`）：L3 详细设计素材（API/字段/错误码/退出 checklist），配套 v3.0
- 供应链扩展文档保持独立，不与基础规格合并为单一大文档；后续实施 plan 应引用本索引中的权威路径。
- 供应链扩展以 v3.0 文档基线为准；Phase 0（IAM）、Phase 1（物料域）已落地；原 Phase 2 报价/BOM/导出已被智能算量 v2 干净切换取代，无兼容入口，后续 Phase 推进顺序与计划入口以本索引及主 spec 为准。
- 供应链 IAM 采用干净切换策略，不为旧 `admin_users/admin_sessions` 保留兼容桥接。

## 决策优先级

```
主 spec v3.0（核心架构 + 不变量）
       ▲
       │  plan 与 L3 ref 不能反向修改
       │
   L3 reference v3.0（详细设计素材库）
       ▲
       │  plan 可临时偏离（plan banner 说明）
       │
   各 phase plan（p0-01..04, p1-*, p2-*, p3-*）
```

- 主 spec 是最高权威；L3 ref 与 plan 不能违反主 spec 的不变量
- L3 ref 与 plan 冲突时以 plan 为准（实施验证），但偏离应在 plan banner 说明
- 已执行的 plan 中的任务拆解可以细化 L3 ref，但**不能反向改变主 spec 核心设计**；若需要，先回主 spec 修订

## 冲突处理

- 当供应链扩展文档与基础规格或当前代码实现存在差异时，应先在任务级实施计划中明确前置改造、影响范围和验证方式。
- 当文档路径发生变化时，以 `docs/superpowers/specs/` 下的文档作为当前实施依据。
- 历史迁移副本不作为新的开发实施入口；如出现旧路径引用，应更新到本索引列出的权威路径。
