# Superpowers 规格文档索引

## 当前权威规格

- [AI 装修渲染平台需求文档](2026-05-02-ai-interior-platform-requirements.md)
- [AI 装修渲染平台产品设计文档](2026-05-02-ai-interior-platform-product-design.md) — MVP 基线规格：主流程已演进为逐空间渲染（render-space），其中整户渲染/等待页描述为历史口径
- [AI 装修渲染平台设计文档](2026-05-02-ai-interior-platform-design.md) — MVP 基线规格：主流程已演进为逐空间渲染（render-space），其中整户渲染/等待页描述为历史口径
- [AI 装修渲染平台技术架构及选型文档](2026-05-02-ai-interior-platform-technical-architecture.md)
- [供应链能力扩展设计文档](2026-06-05-supply-chain-extension-design.md) — **v3.0**（L1+L2 主 spec）
- [供应链能力扩展 L3 详细设计参考](2026-06-05-supply-chain-extension-l3-reference.md) — **v3.0**（配套主 spec）
- [智能算量 v2 设计](2026-06-21-intelligent-quantity-v2-design.md) — 取代旧 quote 域与 SU v1 协议，无兼容入口
- [管理端列表页样式规范](2026-06-28-admin-list-page-style-spec.md) — 管理端列表页统一骨架与样式约定
- [AI 模型配置中心设计](2026-06-30-ai-model-registry-design.md) — AI 模型注册中心、租户默认模型与渲染协议工厂的权威设计说明
- [轻量应用服务器规范化生产部署设计](2026-07-02-lighthouse-production-deployment-design.md) — 单机生产加固、不可变镜像发布、显式迁移、异机备份与托管服务演进边界
- [Scene-first 确定性效果图渲染架构](2026-07-18-scene-first-rendering-architecture.md) — **当前渲染目标态权威规格**：SceneSpec + 确定性 3D/PBR + 可选 AI 受限增强
- [AI 渲染优化计划（L1→L4 忠实度阶梯）](2026-07-04-ai-render-optimization-plan.md) — 历史生成式渲染优化路线；已落地工程能力继续复用，不再作为目标态实施主线
- [AI 渲染全方案蓝图](2026-07-04-ai-render-full-solution-blueprint.md) — 历史“控制图 + 生成模型”整体蓝图，已被 Scene-first 规格取代
- [AI 渲染评审维度清单](2026-07-05-ai-render-review-dimensions-checklist.md) — 渲染方案评审维度与检查项

## 当前实施计划入口

供应链扩展 Phase 0–1（IAM、物料域）已落地，原 Phase 2 报价域已被智能算量 v2 干净切换取代；以下为各阶段实施计划：

- [AI 装修渲染平台 MVP 实施计划](../plans/2026-05-02-ai-interior-platform-mvp-implementation-plan.md)
- [Scene-first 确定性渲染架构迁移实施计划](../plans/2026-07-18-scene-first-rendering-migration-implementation-plan.md)
- [SCENE-001 SceneSpecV1 契约与影子 Builder 实施计划](../plans/2026-07-18-task-scene-001-scenespec-v1-shadow-builder-implementation-plan.md)
- [RENDER-001 确定性渲染器能力 spike 实施计划](../plans/2026-07-19-task-render-001-deterministic-renderer-spike-implementation-plan.md) — 已完成（GO / Blender 4.5.11 LTS EEVEE）
- [RENDER-002 PBR 基础图生产管线实施计划](../plans/2026-07-20-task-render-002-pbr-base-production-pipeline-implementation-plan.md) — 已完成（2026-07-21，真实 Blender production smoke 与用户人工验收通过）
- [QUALITY-001 确定性结构与基础图质量闸实施计划](../plans/2026-07-21-task-quality-001-deterministic-quality-gate-implementation-plan.md) — 已完成（2026-07-22，真实 Blender、人工独立交付验收与全量回归通过）
- [SHADOW-001 新旧链双轨影子评测实施计划](../plans/2026-07-22-task-shadow-001-dual-pipeline-evaluation-implementation-plan.md) — 工程实现与自动化验证已完成；上线前仅做默认租户正式 AI 回归烟测，PBR/shadow 保持关闭。统计型影子评测与准入结论移出本次范围。
- [ROLLOUT-001 运营平台正式渲染链路开关实施计划](../plans/2026-07-22-task-rollout-001-operator-toggle-implementation-plan.md) — 工程与自动化验证已完成；待微信开发者工具中以默认租户完成 `AI → PBR → AI` 真实流程验收。
- DEPLOY-001 轻量应用服务器规范化生产部署实施计划
- AI-001 AI 模型配置中心、供应链 P0-01~P0-04、P1-01~P1-02、智能算量 v2 等阶段任务级计划已随对应阶段落地归档清理，不再作为开发依据。

以下 P2 报价计划已废弃并删除，仅作历史记录，不再作为开发依据（被智能算量 v2 干净切换取代）：

- ~~供应链 P2-01 报价域骨架实施计划~~ — 已废弃
- ~~供应链 P2-02 SU 接入实施计划~~ — 已废弃
- ~~供应链 P2-03 报价 BOM UI 实施计划~~ — 已废弃
- ~~供应链 P2-04 物料映射与报价导出实施计划~~ — 已废弃

## 文档关系

- 2026-05-02 系列文档是当前 AI 装修渲染平台的基础规格，覆盖 MVP 主链路、产品范围、技术架构与演进约束。
- 2026-07-18 Scene-first 规格是户型结构图到效果图目标架构的最高优先级实施依据；2026-07-04 生成式渲染优化方案与其冲突时，以 Scene-first 规格为准，已落地的工程正确性能力继续保留。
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
