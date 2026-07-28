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
- [AI 唯一生产渲染链优化设计](2026-07-24-ai-only-production-rendering-design.md) — **已确认的当前渲染目标态权威规格**：带家具布局 → 同源白模/Semantic/实例图 → 多图 AI 主渲染 → 结构质量闸与局部修复；已删除 PBR/Blender/shadow，Liblib、旧 Refiner 与单图协议在供应商 Spike GO 后退出
- [阶段 B AI 渲染质量评测与结构语义裁决设计](2026-07-26-ai-render-stage-b-quality-evaluation-design.md) — **已确认（2026-07-26）**；细化固定评测集、Q0-Q2 版本化报告、Q3 结构语义、`quality_vlm` shadow 与准入证据
- [阶段 C 针对性重试、局部修复与候选裁决设计](2026-07-26-ai-render-stage-c-retry-local-repair-design.md) — **已确认（2026-07-26）**；冻结 `off/plan_only/execute`、候选优先质量闸、单 bbox 修复、保护区漂移硬闸、一次全局重生成和生产准入边界
- [Scene-first 确定性效果图渲染架构](2026-07-18-scene-first-rendering-architecture.md) — 历史 PBR 在线主链规格；SceneSpec、布局、编译和评测能力继续复用
- [AI 渲染优化计划（L1→L4 忠实度阶梯）](2026-07-04-ai-render-optimization-plan.md) — 历史增量路线；已落地能力由 2026-07-24 AI 唯一生产链设计重新收编
- [AI 渲染全方案蓝图](2026-07-04-ai-render-full-solution-blueprint.md) — 历史“控制图 + 生成模型”整体蓝图；可复用能力已由 2026-07-24 AI 唯一生产链设计重新收编
- [AI 渲染评审维度清单](2026-07-05-ai-render-review-dimensions-checklist.md) — 渲染方案评审维度与检查项

## 当前实施计划入口

供应链扩展 Phase 0–1（IAM、物料域）已落地，原 Phase 2 报价域已被智能算量 v2 干净切换取代；以下为各阶段实施计划：

- [AI 装修渲染平台 MVP 实施计划](../plans/2026-05-02-ai-interior-platform-mvp-implementation-plan.md)
- [Scene-first 确定性渲染架构迁移实施计划](../plans/2026-07-18-scene-first-rendering-migration-implementation-plan.md) — 历史实施记录，不再作为在线生产目标态入口
- [SCENE-001 SceneSpecV1 契约与影子 Builder 实施计划](../plans/2026-07-18-task-scene-001-scenespec-v1-shadow-builder-implementation-plan.md)
- [RENDER-001 确定性渲染器能力 spike 实施计划](../plans/2026-07-19-task-render-001-deterministic-renderer-spike-implementation-plan.md) — 已完成（GO / Blender 4.5.11 LTS EEVEE）
- [RENDER-002 PBR 基础图生产管线实施计划](../plans/2026-07-20-task-render-002-pbr-base-production-pipeline-implementation-plan.md) — 已完成的历史工程记录；PBR 运行时代码按新设计退出
- [QUALITY-001 确定性结构与基础图质量闸实施计划](../plans/2026-07-21-task-quality-001-deterministic-quality-gate-implementation-plan.md) — 已完成的 PBR 质量工程记录；通用结构规则按新 AI 链需要选择性复用
- [SHADOW-001 新旧链双轨影子评测实施计划](../plans/2026-07-22-task-shadow-001-dual-pipeline-evaluation-implementation-plan.md) — 已完成的历史工程记录；不再作为在线 PBR 准入入口
- [ROLLOUT-001 运营平台正式渲染链路开关实施计划](../plans/2026-07-22-task-rollout-001-operator-toggle-implementation-plan.md) — 已完成的历史工程记录；`AI → PBR → AI` 在线验收不再执行
- [AI-RENDER-CLEANUP-001 PBR/Blender/Shadow 代码库清理实施计划](../plans/2026-07-24-task-ai-render-cleanup-001-pbr-blender-shadow-cleanup-implementation-plan.md) — 已完成；AI 是当前唯一渲染运行链，历史检查点仅供审计恢复
- [AI-RENDER-100 供应商能力 Spike 实施计划](../plans/2026-07-24-task-ai-render-100-provider-capability-spike-implementation-plan.md) — 已完成，有条件 GO
- [AI-RENDER-200 契约与输入正确性实施计划](../plans/2026-07-24-task-ai-render-200-contract-input-correctness-implementation-plan.md) — 已完成；阶段 A 输入冻结、ControlBundle、preflight 和 provenance 基线
- [AI-RENDER-300 评测基础与 Q0-Q2 实施计划](../plans/2026-07-26-task-ai-render-300-evaluation-q0-q2-implementation-plan.md) — 已完成；版本化质量报告、Q0-Q2 shadow 规则、异步质量链路与固定评测基线，仅内部测试
- [AI-RENDER-400 Q3 结构语义质量实施计划](../plans/2026-07-26-task-ai-render-400-q3-semantic-quality-implementation-plan.md) — 已完成（2026-07-27，正式人工准入 `GO`）
- [AI-RENDER-500 阶段 C 针对性重试、局部修复与候选裁决实施计划](../plans/2026-07-26-task-ai-render-500-targeted-retry-local-repair-implementation-plan.md) — 功能完成、公开生产阻塞；阶段 C 为 `EXTEND`，C9-R1 内部演练门已 `PASS`
- [AI-RENDER-500 C9-R1 Q3 离线保守回放实施计划](../plans/2026-07-27-task-ai-render-500-c9-r1-offline-q3-conservative-replay-implementation-plan.md) — 已完成；39 输出/63 panel 零新增付费回放，内部演练门 `PASS`
- [AI-RENDER-600 D6-A 自动化工程验收实施计划](../plans/2026-07-28-task-ai-render-600-d6-a-automated-engineering-acceptance-implementation-plan.md) — 已完成；后端全量 2009 passed，两端与静态门禁通过
- [AI-RENDER-600 D6-B 专用内部租户受控演练实施计划](../plans/2026-07-28-task-ai-render-600-d6-b-internal-controlled-drill-implementation-plan.md) — 已完成；3 个真实输出人工 PASS，结论 `INTERNAL_DRILL_PASS`，最终模式 `off`
- [AI-RENDER-600 D6-C 公开生产质量准入实施计划](../plans/2026-07-28-task-ai-render-600-d6-c-production-quality-admission-implementation-plan.md) — 延期；C0-C1 已完成，C2-C3 未执行，阶段 C 仍为 `EXTEND`
- [AI-RENDER-600 D6-C1 受控准入口径冻结实施计划](../plans/2026-07-28-task-ai-render-600-d6-c1-controlled-admission-freeze-implementation-plan.md) — 已完成；冻结 100% 人工复核、54 输出受控证据边界、summary-v2 与双人 freeze 工具
- [AI-RENDER-600 D7-A 工程链路与内部演练归档实施计划](../plans/2026-07-28-task-ai-render-600-d7-a-engineering-internal-archive-implementation-plan.md) — 已完成；状态为“工程完成、内部演练完成、公开生产阻塞”
- [AI-RENDER-600 阶段 D AI 唯一在线链切换实施计划](../plans/2026-07-27-task-ai-render-600-ai-only-online-cutover-implementation-plan.md) — 工程完成、内部演练完成、公开生产阻塞；AI-RENDER-610 L0 结论 `BLOCKED`，公开自动交付仍需阶段 C `GO`
- [AI-RENDER-600 尽快上线受控演练路线调整实施计划](../plans/2026-07-27-task-ai-render-600-fast-track-controlled-drill-plan-adjustment-implementation-plan.md) — 双门路线：先完成内部真实演练，链路稳定后集中执行一次正式 calibration/holdout
- [AI-RENDER-610 受控生产环境上线实施计划](../plans/2026-07-28-task-ai-render-610-controlled-production-launch-implementation-plan.md) — 阻塞；L0 已完成并结论 `BLOCKED`，待外部生产资源就绪
- [AI-RENDER-610 L0 零付费生产上线预检实施计划](../plans/2026-07-28-task-ai-render-610-l0-production-preflight-implementation-plan.md) — 已完成；本地资产通过，远端候选、GitHub/腾讯云/COS/生产配置和微信真机未就绪
- DEPLOY-001 轻量应用服务器规范化生产部署实施计划
- AI-001 AI 模型配置中心、供应链 P0-01~P0-04、P1-01~P1-02、智能算量 v2 等阶段任务级计划已随对应阶段落地归档清理，不再作为开发依据。

以下 P2 报价计划已废弃并删除，仅作历史记录，不再作为开发依据（被智能算量 v2 干净切换取代）：

- ~~供应链 P2-01 报价域骨架实施计划~~ — 已废弃
- ~~供应链 P2-02 SU 接入实施计划~~ — 已废弃
- ~~供应链 P2-03 报价 BOM UI 实施计划~~ — 已废弃
- ~~供应链 P2-04 物料映射与报价导出实施计划~~ — 已废弃

## 文档关系

- 2026-05-02 系列文档是当前 AI 装修渲染平台的基础规格，覆盖 MVP 主链路、产品范围、技术架构与演进约束。
- 2026-07-24 AI 唯一生产渲染链设计是户型结构图到效果图目标架构的最高优先级实施依据；与 2026-07-18 Scene-first 在线 PBR 主链或 2026-07-04 历史生成式方案冲突时，以 2026-07-24 设计为准。
- 2026-07-18 Scene-first 已降级为历史架构；其中 SceneSpec、确定性布局、通用场景编译、资产版本和质量规则按新 AI 链需要复用，PBR/Blender 运行时不再保留。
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
