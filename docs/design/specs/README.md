# 规格与计划索引

本目录只保留当前有效的设计规格；`../plans/` 只保留进行中的实施计划。过期规格与已完成计划直接删除，需要追溯时查 Git 历史（2026-10-12 架构调整后清理了全部历史归档）。

## 当前产品主链

- [户型编辑器重构设计](2026-10-05-floorplan-editor-rebuild-design.md) — 户型导入、本机方案编辑、2D/3D 查看与本机保存的最高依据。M0–M4 已在本地完成并合并 `main`；2026-10-10 取消云端同步，2026-10-12 删除云端方案接口。未推送、未发布，真机与部署后联验待完成。
- [户型方案效果图生成实施计划](../plans/2026-10-11-task-render-doc-plan-document-rendering-implementation-plan.md) — RENDER-DOC：方案文档 → 逐房间 SceneSpec → 现有渲染 worker；自动取景与换角度候选、资产比例校验、厨房台面件长方体体量、风格优先。000–005 本地完成并经真实出图验证；006 效果评估、生产资产重新派生待进行。
- [AI 唯一生产渲染链设计](2026-07-24-ai-only-production-rendering-design.md) — 渲染 worker 主链（白模 / 语义 / 几何控制图 → 多图 AI 主渲染 → 质量闸与恢复）的权威规格；输入入口已由方案出图重建。
- [渲染异常收敛路径不变量](2026-07-25-render-convergence-invariants.md) — Worker 配置异常、快照三态、scene/job 终态与 fencing 的维护约束。
- [阶段 B 质量评测与结构语义裁决设计](2026-07-26-ai-render-stage-b-quality-evaluation-design.md) — Q0–Q3 质量报告契约与准入语义（离线评测语料与脚本已删除，契约 schema 保留在 `apps/api/eval/schemas/`）。
- [阶段 C 针对性重试、局部修复与候选裁决设计](2026-07-26-ai-render-stage-c-retry-local-repair-design.md) — 线上恢复编排与候选裁决。
- [渲染效果真实感与构图优化设计](2026-09-14-render-visual-quality-optimization-design.md) 及 [实施计划](../plans/2026-09-14-render-visual-quality-optimization-implementation-plan.md) — RENDER-VIS，实施中（000–006 部分完成，007 未开始）。
- [AI 渲染评审维度清单](2026-07-05-ai-render-review-dimensions-checklist.md) — 渲染相关方案开工前的自检矩阵。

## 设计资产

- [设计资产运营管理设计](2026-08-02-design-asset-operations-management-design.md) — 资产身份、版本、审核、生命周期与运营权限。
- [设计模型自动派生优化设计](2026-08-14-design-model-derivation-optimization-design.md) — FBX/OBJ 单源上传、自动派生、`ai_control` 与外观图分离。M0–M4 已完成（M4 AI 控制接入在线默认 `control-renderer-v7`），M5 其他源格式未开始。派生器当前为 v7（2026-10-12：修正三角朝向与拐角法线，见 RENDER-DOC 计划）。
- [风格模板全局封面资产设计](2026-08-23-style-cover-global-asset-design.md) — 全局封面独立资产与平台权限治理（已实施）。

## 平台、供应链与运维

- [AI 模型配置中心设计](2026-06-30-ai-model-registry-design.md) — 模型注册、租户默认模型与渲染协议工厂。
- [管理端 Web 全局设计规范](2026-06-28-admin-list-page-style-spec.md)
- [供应链能力扩展设计](2026-06-05-supply-chain-extension-design.md)（v3.0 主 spec）与 [L3 详细设计参考](2026-06-05-supply-chain-extension-l3-reference.md)（配套 v3.0）
- [工作流审核模块设计](2026-12-01-workflow-approval-design.md) — 通用串行角色审批流、拆开导入来源与提审批次、已上架产品供应商只读、批次内部分审核通过与无审批流自动免审设计定稿，配套[整体技术设计方案与实施计划](../plans/2026-12-02-workflow-approval-implementation-plan.md)及[交互原型](../prototypes/2026-12-01-workflow-product-approval.html)。
- [智能算量 v2 设计](2026-06-21-intelligent-quantity-v2-design.md)、[项目管理前端设计](2026-06-21-project-management-frontend-design.md)、[智能算量数据接入与紧凑列表设计](2026-06-22-quantity-mock-ui-design.md)、[智能算量只读详情与操作页导航设计](2026-06-23-quantity-readonly-detail-operation-navigation-design.md)
- [轻量应用服务器规范化生产部署设计](2026-07-02-lighthouse-production-deployment-design.md) — 操作步骤见 `docs/release/runbooks/`。

## 文档关系与优先级

- 户型导入、方案编辑与保存以户型编辑器重构设计为准；方案出图入口以 RENDER-DOC 计划为准；渲染 worker 内部以 AI 唯一生产渲染链设计为准。
- 供应链扩展两份文档必须保持同版本：主 spec 为最高权威，L3 reference 与实施计划不得违反主 spec 不变量；Phase 0（IAM）、Phase 1（物料域）已落地，原 Phase 2 报价域已被智能算量 v2 干净切换取代，IAM 不为旧 `admin_users/admin_sessions` 保留兼容桥接。
- 文档与代码不一致时，先在进行中的计划里写明前置改造、影响范围和验证方式；计划完成后把仍有效的结论写回规格，再删除计划。
