# Superpowers specs索引

2026-10-05 更新：[户型编辑器重构设计](2026-10-05-floorplan-editor-rebuild-design.md)（修订 4，M2 普通平层阶段评审通过、交付固化（2026-10-08），M3 本地完成、M4 本地验收通过，两仓已合并本地 main（2026-10-09；真机与部署后联验待完成，未推送发布））从需求出发重建户型布局模块：小程序端 2D/3D 编辑、参数化家具、云端保存，AI 渲染作为二期。先完成新架构闭环验证（M1），再按[清理清单](2026-10-05-floorplan-editor-rebuild-cleanup-manifest.md)删除旧布局求解、服务端改墙、旧 3D 预览和 prepare/冻结入口，下列相关规格与计划随之删除或归档。

2026-09-08 更新：[剩余 28 类物品生成能力专项盘点](../../history/reports/2026-09-08-semantic-layout-remaining-category-audit.md)后的六类生成、书桌净空及保存模型身份保护已实施，最终工程审核及 1268 项扩大回归通过。用户确认模型停用/删除后的重新选模确认场景暂缓，不作为本轮阻断项；005 按用户确认只使用独立桌椅，新布局不再使用完整套组，历史冻结读取保留。004/005 工程部分通过，仍待 006 统一实模/性能验收。

## 当前权威规格

- [AI 装修渲染平台需求文档](2026-05-02-ai-interior-platform-requirements.md)
- [AI 装修渲染平台产品设计文档](2026-05-02-ai-interior-platform-product-design.md) — MVP 基线规格：主流程已演进为逐空间渲染（render-space），其中整户渲染/等待页描述为历史口径
- [AI 装修渲染平台设计文档](2026-05-02-ai-interior-platform-design.md) — MVP 基线规格：主流程已演进为逐空间渲染（render-space），其中整户渲染/等待页描述为历史口径
- [AI 装修渲染平台技术架构及选型文档](2026-05-02-ai-interior-platform-technical-architecture.md)
- [供应链能力扩展设计文档](2026-06-05-supply-chain-extension-design.md) — **v3.0**（L1+L2 主 spec）
- [供应链能力扩展 L3 详细设计参考](2026-06-05-supply-chain-extension-l3-reference.md) — **v3.0**（配套主 spec）
- [智能算量 v2 设计](2026-06-21-intelligent-quantity-v2-design.md) — 取代旧 quote 域与 SU v1 协议，无兼容入口
- [项目管理前端设计](2026-06-21-project-management-frontend-design.md) — 项目主数据前端闭环与智能算量关联入口
- [智能算量 Mock 数据与紧凑列表设计](2026-06-22-quantity-mock-ui-design.md) — 当前管理端 Quantity repository 与内置验收样例
- [智能算量只读详情与操作页导航设计](2026-06-23-quantity-readonly-detail-operation-navigation-design.md) — 当前详情、材料匹配、版本、导出与同步异常页面职责
- [管理端 Web 全局设计规范](2026-06-28-admin-list-page-style-spec.md) — 管理端全局布局、Token、组件模式与列表页统一约定
- [AI 模型配置中心设计](2026-06-30-ai-model-registry-design.md) — AI 模型注册中心、租户默认模型与渲染协议工厂的权威设计说明
- [轻量应用服务器规范化生产部署设计](2026-07-02-lighthouse-production-deployment-design.md) — 单机生产加固、不可变镜像发布、显式迁移、异机备份与托管服务演进边界
- [AI 唯一生产渲染链优化设计](2026-07-24-ai-only-production-rendering-design.md) — **已确认的当前渲染目标态权威规格**：带家具布局 → 同源白模/Semantic/实例图 → 多图 AI 主渲染 → 结构质量闸与局部修复；已删除 PBR/Blender/shadow，Liblib、旧 Refiner 与单图协议在供应商 Spike GO 后退出
- [渲染异常收敛路径不变量](2026-07-25-render-convergence-invariants.md) — Worker 配置异常、快照三态、scene/job 终态和 fencing 的维护约束
- [阶段 B AI 渲染质量评测与结构语义裁决设计](2026-07-26-ai-render-stage-b-quality-evaluation-design.md) — **已确认（2026-07-26）**；细化固定评测集、Q0-Q2 版本化报告、Q3 结构语义、`quality_vlm` shadow 与准入证据
- [阶段 C 针对性重试、局部修复与候选裁决设计](2026-07-26-ai-render-stage-c-retry-local-repair-design.md) — **已确认（2026-07-26，2026-07-28 补充质量门禁模式）**；冻结 `off/plan_only/execute`、Q2/Q3 `off/shadow/enforce`、候选优先质量闸、单 bbox 修复、保护区漂移硬闸、一次全局重生成和生产准入边界
- [AI 渲染评审维度清单](2026-07-05-ai-render-review-dimensions-checklist.md) — 渲染方案评审维度与检查项
- [渲染效果真实感与构图优化方案](2026-09-14-render-visual-quality-optimization-design.md) — **v1，文档已整理、实施未开始**：外窗、分表面材质、光照、用户可选构图建议、视觉评价与运营配置；复用现有 AI 链和冻结契约
- [户型编辑器重构设计](2026-10-05-floorplan-editor-rebuild-design.md) — **修订 4，M2 普通平层阶段评审通过、交付固化（2026-10-08），M3 本地完成、M4 本地验收通过，两仓已合并本地 main（2026-10-09；真机与部署后联验待完成，未推送发布）（2026-10-07）**：方案文档为唯一事实、墙图推导房间与身份继承、模板化默认布置与客餐厅联合比较、Canvas 2D 编辑、three.js 参数化 3D 查看与替换、2D/3D 过渡、云端保存与同步状态机；先验证闭环再清理旧链路；AI 渲染二期接入
- [户型编辑器重构清理清单](2026-10-05-floorplan-editor-rebuild-cleanup-manifest.md) — **M3 执行中（2026-10-08）**：逐文件列出保留、丢弃、删除、改写项，备份与恢复演练步骤
- [效果图页面用户自主相机设计](2026-08-03-render-space-user-camera-design.md) — **当前已实施方案**：用户在 3D 空间中提交完整相机，预览、SceneSpec 和三类控制图使用同一冻结相机；系统最佳视角和 2D 机位双轨已退出。取景方式由户型编辑器重构设计二期修订，冻结相机契约保留
- [设计资产运营管理设计](2026-08-02-design-asset-operations-management-design.md) — **实施中（阶段 A）**：资产身份、版本、审核、生命周期和运营权限基线；模型输入与派生规则已由 ASSET-MODEL-001 覆盖
- [设计模型自动派生优化设计](2026-08-14-design-model-derivation-optimization-design.md) — **已确认（M0–M3 已完成；M4 未开始）**：FBX 单源上传、COS 自动入库、`preview_lod1/lod2` 小程序交付、`ai_control` 与外观参考分离；明确不生成 `preview_lod0`
- [统一物品类别与布局规则优化方案](2026-09-07-semantic-layout-category-optimization-design.md) — **布局规则部分已被户型编辑器重构设计取代；类别目录与管理端维护部分仍有效**：原统一物品类别 + 空间/功能区上下文 + 可复用布局规则方案（修订 4）
- 户型布局算法与二维表达优化方案（`2026-09-23-floorplan-layout-quality-optimization-design.md`）— **已被户型编辑器重构设计取代**；旧未提交文件已于 M3 按清单备份并清理，不带入本分支。
- 户型布局功能分区与家具组合重构优化方案（`2026-09-28-floorplan-functional-layout-refactor-design.md`）— **已被户型编辑器重构设计取代**；旧未提交文件已于 M3 按清单备份并清理，不带入本分支。
- [风格模板全局封面资产与平台治理设计](2026-08-23-style-cover-global-asset-design.md) — **已定案，任务计划已创建（#8；阶段 0 为第一项）**：全局封面独立资产、平台权限治理、COS/MinIO 可重入迁移及 C 端稳定缓存身份

## 当前plans入口

供应链扩展 Phase 0–1（IAM、物料域）已落地，原 Phase 2 报价域已被智能算量 v2
干净切换取代。当前只保留仍可作为实施入口或准入证据的文档：

- [AI 装修渲染平台 MVP plans](../plans/2026-05-02-ai-interior-platform-mvp-implementation-plan.md)
- [户型方案效果图生成实施计划](../plans/2026-10-11-task-render-doc-plan-document-rendering-implementation-plan.md) — RENDER-DOC-000–005 本地完成并经真实出图验证（2026-10-11/12）：方案文档构建 SceneSpec 复用现有渲染 worker，按房间自动取景，小程序结果页逐房间出图；资产派生修正三角朝向与拐角法线。未推送、未发布；RENDER-DOC-006 效果评估与生产资产重派待进行
- [渲染效果真实感与构图优化实施计划](../plans/2026-09-14-render-visual-quality-optimization-implementation-plan.md) — RENDER-VIS-000–007，均未开始实施；按基线、输入表现、构图、评价、运营和联合验收推进
- [统一物品类别与布局规则优化总plans](../plans/2026-09-07-semantic-layout-category-optimization-implementation-plan.md) — **布局规则相关任务（含 005/006 及后续 LQ/FLR 入口）已被户型编辑器重构设计取代，不再推进**；原 SEM-LAYOUT-001–004 记录保留备查
- [#5 绑定上下文与 #8 全局封面治理总plans](../plans/2026-08-23-style-binding-cover-remediation-rollout-plan.md) — 7 个任务计划已创建；第一项为 STYLE-COVER-001-P0 权限止血。#5 绑定上下文部分已被户型编辑器重构设计取代，#8 全局封面仍有效
- [DEPLOY-001 轻量应用服务器规范化生产部署plans](../plans/2026-07-02-task-deploy-001-lighthouse-production-deployment-implementation-plan.md)
- [AI-RENDER-100 供应商能力 Spike 报告](../plans/2026-07-24-task-ai-render-100-spike-report.md) — 有条件 `GO`
- [AI-RENDER-300 B1 评测报告](../plans/2026-07-26-ai-render-300-b1-evaluation-report.md) — Q0-Q2 评测基线
- [AI-RENDER-400 Q3 Pilot 准入记录](../plans/2026-07-26-ai-render-400-q3-pilot-admission-record.md) — 正式记录结论 `EXTEND`
- [AI-RENDER-500 阶段 C 实施总记录](../plans/2026-07-26-task-ai-render-500-targeted-retry-local-repair-implementation-plan.md) — 工程完成，阶段 C `EXTEND`
- [AI-RENDER-500 阶段 C 准入记录](../plans/2026-07-26-ai-render-500-stage-c-admission-record.md) — calibration 与 C9-R1 正式证据
- [AI-RENDER-600 阶段 D 总计划与归档](../plans/2026-07-27-task-ai-render-600-ai-only-online-cutover-implementation-plan.md) — 工程与内部演练完成，公开生产阻塞
- [AI-RENDER-600 D6-C 公开生产质量准入](../plans/2026-07-28-task-ai-render-600-d6-c-production-quality-admission-implementation-plan.md) — C0-C1 完成，C2-C3 延期
- [AI-RENDER-610 受控生产环境上线](../plans/2026-07-28-task-ai-render-610-controlled-production-launch-implementation-plan.md) — L0 `BLOCKED` 为历史快照；用户确认 production 已有真实流量，精确 SHA/config 待 AI-RENDER-620 R0 补证
- [AI-RENDER-620 真实户型输入保真与三图风格控制整改](../plans/2026-07-29-task-ai-render-620-input-fidelity-style-ref-implementation-plan.md) — 已完成（2026-08-20；R8 体验版任务 b374eb0c 人工验收通过，非统计质量准入）
- WX-REPO-001 微信小程序独立仓库迁移plans — 已完成（2026-08-11），原文随小程序仓库迁移删除，通过 Git 历史追溯
- [ASSET-MODEL-001 派生产物配置契约plans](../plans/2026-08-14-task-ASSET-MODEL-001-artifact-profile-contract-implementation-plan.md) — 已完成；设计模型自动派生 M0
- [ASSET-MODEL-002 FBX/OBJ 源文件直传与加工任务plans](../plans/2026-08-14-task-ASSET-MODEL-002-fbx-source-ingestion-implementation-plan.md) — 已完成；设计模型自动派生 M1
- [ASSET-MODEL-003 FBX/OBJ 自动派生plans](../plans/2026-08-14-task-ASSET-MODEL-003-fbx-auto-derivation-implementation-plan.md) — 已完成（2026-08-20，腾讯云项人工验收通过）；设计模型自动派生 M2
- [路线 B 派生 GLB 接入场景编译 preview_lod plans](../plans/2026-08-16-task-ASSET-MODEL-B-derived-preview-lod-implementation-plan.md) — 已完成（2026-08-20 小程序人工验收通过）；设计模型自动派生 M3（主计划任务 ASSET-MODEL-004）

已完成的 AI-RENDER-000/200、B2.5-B2.8、C1-C9、D0-D7-A 和 L0 任务级计划已将关键
结论合并到上述总记录，原文仅通过 Git 历史追溯。AI-001、供应链 P0/P1 和智能算量 v2
等已落地任务也不再保留逐任务计划。

旧 P2 报价计划已随智能算量 v2 干净切换删除，不在当前索引保留占位入口。

## 文档关系

- 2026-05-02 系列文档是当前 AI 装修渲染平台的基础规格，覆盖 MVP 主链路、产品范围、技术架构与演进约束。
- 2026-07-24 AI 唯一生产渲染链设计是户型结构图到效果图目标架构的最高优先级实施依据。
- 2026-10-05 户型编辑器重构设计是户型导入、布局编辑、3D 查看与方案保存的最高优先级依据；与墙体编辑、绑定准备、布局规则及 LQ/FLR 方案冲突时以该文档为准。渲染 worker 主链仍以 2026-07-24 设计为准，其输入入口由重构设计二期重建。
- 2026-09-07 统一物品类别与布局规则优化方案（修订 4，布局规则部分已被取代）保持类别目录唯一与独立空间 / 功能区上下文；空间偏好不突破硬约束，不产生“房间 × 物品”交叉分类。页面设计已确认，设计稿修订 3 同步可选空间 / 功能区查找、搜索 / 查看全部 / 保留选择，查找值不持久化且不影响渲染身份。推荐由系统维护，暂不提供租户空间规则覆盖；现有字段、管理端、自定义映射、资产生命周期、统一绑定快照和用户确认相机保持。SEM-LAYOUT-001–003 已完成；SEM-LAYOUT-004 尚未完成整体验收，SEM-LAYOUT-005 进行中；真实模型、安装资料与完整性能按用户确认统一在 006 验收，006 进行中（本地自动验收，尚未发布切换）。
- 旧“控制图 + 生成模型”、Scene-first/PBR、Blender/shadow 规格、逐任务计划和离线评测
  记录已从当前文档集删除；需要审计时通过 Git 历史和阶段 D 总记录追溯。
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

- 当供应链扩展文档与基础规格或当前代码实现存在差异时，应先在任务级plans中明确前置改造、影响范围和验证方式。
- 当文档路径发生变化时，以 `docs/design/specs/` 下的文档作为当前实施依据。
- 历史迁移副本不作为新的开发实施入口；如出现旧路径引用，应更新到本索引列出的权威路径。

### 户型编辑器 M3 历史归档

- [2026-07-28-floorplan-wall-editing-design](../../history/superseded-specs/2026-07-28-floorplan-wall-editing-design.md)（已取代，历史记录）
- [2026-08-23-style-binding-context-propagation-design](../../history/superseded-specs/2026-08-23-style-binding-context-propagation-design.md)（已取代，历史记录）
- [2026-07-28-task-W9.6-floorplan-wall-editing-implementation-plan](../../history/completed-plans/2026-07-28-task-W9.6-floorplan-wall-editing-implementation-plan.md)（已取代，历史记录）
