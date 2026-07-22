# Scene-first 确定性渲染架构迁移实施计划

- 日期：2026-07-18
- 状态：进行中（QUALITY-001、SHADOW-001 已完成；ROLLOUT-001 工程与自动化验证已完成，待微信开发者工具真实流程验收）
- 依据规格：[Scene-first 确定性效果图渲染架构](../specs/2026-07-18-scene-first-rendering-architecture.md)
- 关联主计划：[AI 装修渲染平台 MVP 实施计划](2026-05-02-ai-interior-platform-mvp-implementation-plan.md)
- 下一任务：ROLLOUT-001 运营平台正式渲染链路开关（步骤 6 微信开发者工具真实流程验收）
- 当前已创建任务级实施计划：[SCENE-001](2026-07-18-task-scene-001-scenespec-v1-shadow-builder-implementation-plan.md)、[SCENE-002](2026-07-18-task-scene-002-scenespec-snapshot-binding-implementation-plan.md)、[ASSET-001](2026-07-18-task-asset-001-design-asset-pbr-material-domain-implementation-plan.md)、[STYLE-001](2026-07-18-task-style-001-stylekit-evolution-implementation-plan.md)、[COMPILER-001](2026-07-18-task-compiler-001-scene-compiler-preview-implementation-plan.md)、[RENDER-001](2026-07-19-task-render-001-deterministic-renderer-spike-implementation-plan.md)、[RENDER-002](2026-07-20-task-render-002-pbr-base-production-pipeline-implementation-plan.md)、[QUALITY-001](2026-07-21-task-quality-001-deterministic-quality-gate-implementation-plan.md)、[SHADOW-001](2026-07-22-task-shadow-001-dual-pipeline-evaluation-implementation-plan.md)、[ROLLOUT-001](2026-07-22-task-rollout-001-operator-toggle-implementation-plan.md)

## 1. 目标

将当前“控制图 + 生成模型直接出最终图”主链，分阶段迁移为：

```text
SceneSpec → 确定性场景编译 → PBR 基础图 → 可选 AI 受限增强 → 质量选择
```

迁移过程中保持微信小程序逐空间、逐视角产品流程，保留现有鉴权、配额、幂等、任务状态、场景租约、候选资产和失败重试能力，并通过旁路、影子运行和灰度开关避免一次性切换风险。

## 2. 影响范围

### 后端

- `apps/api/app/domains/scenes/`：SceneSpec、构建、校验、hash 和快照服务；
- `apps/api/app/domains/rendering/`：编排阶段、渲染策略、资产选择与质检；
- `apps/api/app/domains/material/`：只新增渲染资产关联，不污染供应链事实模型；
- 新增设计资产、PBR 材质、StyleKit 和场景产物领域；
- `apps/api/app/db/models.py`、Alembic migrations；
- 渲染器、场景编译器和 AI 增强适配器；
- worker 队列、运行配置、观测和成本留痕。

### 微信小程序

- 2D/3D 布局确认继续保留；
- 3D 预览逐步改为消费权威 SceneSpec/preview GLB；
- 创建任务冻结 SceneSpec revision 和完整相机；
- 等待页展示新的阶段进度；
- 结果页仍只消费 selected 资产。

### 共享契约与管理端

- FastAPI/Pydantic 为 API 契约源；
- OpenAPI 导出和 `packages/api-client` 生成；
- 资产目录、StyleKit、渲染策略和渲染器健康管理界面；
- 评测与影子渲染数据查询。

### 部署

- 后续增加场景编译/渲染 worker 或托管渲染适配器；
- GPU、headless 渲染器或托管服务选型在独立 spike 后确定；
- SCENE-001 不改变部署。

## 3. 执行约定

- 每轮只执行一个任务；任务开始前维护对应任务级实施计划。
- 不做大爆炸重写；新能力先旁路生成、再影子运行、最后灰度接管 selected 资产。
- 任何数据库结构变更同时包含 SQLAlchemy model、Alembic migration 和测试。
- 任何 API 契约变更从 Pydantic/路由开始，随后导出 OpenAPI、生成 client 并执行漂移检查。
- 旧 AI 主链在迁移完成前保留回退，但不得继续作为目标态扩展。
- 影子渲染不向用户展示、不重复扣额度。
- 每个切换任务必须定义 feature flag、退出门槛和回滚边界。
- 现有未提交改动必须原样保留；本迁移只做最小增量。

## 4. 迁移里程碑

### M1：权威 SceneSpec

退出条件：现有结构、布局、风格和机位能够生成确定、可校验、可追溯的 SceneSpec；任务可冻结绑定 SceneSpecSnapshot；小程序与服务端坐标语义一致。

### M2：设计资产与 StyleKit

退出条件：客厅、卧室的标准家具能够解析到版本化 preview/render 资产；基础 PBR 材质和 StyleKit 可用；硬编码 COS 模型映射退出权威路径。

### M3：确定性场景编译与 PBR 基础图

退出条件：代表性客厅、卧室可生成 preview/render 场景、G-buffer 和达到交付下限的 PBR 基础图；结构夹具无漂移。

### M4：双轨影子渲染与灰度

退出条件：新旧链使用同一 SceneSpec 完成固定评测集对比；新链在结构、成功率、P95、成本和美观度达到批准门槛；支持按租户/空间灰度和一键回退。

### M5：AI 受限增强

退出条件：增强器只消费 PBR 与保护数据；结构校验不通过自动选择基础图；增强失败不影响任务成功。

### M6：旧主生成链退役

退出条件：正式流量稳定使用新链，旧链仅保留明确运营回退或完成清理；文档、配置、管理端和评测体系同步收敛。

## 5. 任务列表

### SCENE-001 SceneSpecV1 契约与影子 Builder

- 状态：已完成
- 任务级实施计划：[2026-07-18-task-scene-001-scenespec-v1-shadow-builder-implementation-plan.md](2026-07-18-task-scene-001-scenespec-v1-shadow-builder-implementation-plan.md)
- 目标：在不改数据库、API、小程序和正式渲染行为的前提下，建立 SceneSpecV1 Pydantic 契约、纯函数 Builder、canonical JSON、content hash、来源/默认值语义和金标准测试。
- 上游：`StructureSnapshot`、`SpatialModelBuilder`、家具布局、`StyleTemplate`、场景相机。
- 下游：SCENE-002 持久化、GLB 编译、PBR 渲染、AI 增强和质量对账。
- 验证：`110 passed`（scenes + control_maps + furniture_layout + perspective）；ruff 与 `git diff --check` 通过。

### SCENE-002 SceneSpecSnapshot 持久化与渲染场景冻结绑定

- 状态：已完成
- 任务级实施计划：[2026-07-18-task-scene-002-scenespec-snapshot-binding-implementation-plan.md](2026-07-18-task-scene-002-scenespec-snapshot-binding-implementation-plan.md)
- 目标：新增不可变 SceneSpecSnapshot model/migration/service；每个 RenderScene 绑定一份目标空间 SceneSpec，RenderJob 通过场景快照集合完成整单冻结；创建任务时同事务冻结布局、风格和机位，资产保持明确 unresolved；保持外部 API 向后兼容。
- 前置：SCENE-001 完成。
- 验证：`153 passed`（含审核修复：房间严格匹配、旧槽位兼容、冻结回滚、冻结错误分流）；alembic `260718_scene_spec`；OpenAPI drift / ruff / `git diff --check` 通过。

### ASSET-001 设计资产与 PBR 材质领域骨架

- 状态：已完成
- 任务级实施计划：[2026-07-18-task-asset-001-design-asset-pbr-material-domain-implementation-plan.md](2026-07-18-task-asset-001-design-asset-pbr-material-domain-implementation-plan.md)
- 目标：新增 DesignAsset、PbrMaterialAsset、LOD、许可证来源、版本与状态；通过绑定表关联现有 MaterialSku；导入当前小程序家具 GLB 为种子资产。
- 前置：SCENE-001 完成；可以与 SCENE-002 之后的非冲突部分顺序执行。
- 验证：设计资产域相关 pytest 62 passed；一次性 DB downgrade/upgrade 通过；含审核修复（多租户 seed、激活状态闸、SHA-256/URI、共用 integrity、existing 先校验 seed 身份、已晋升行不复活软删 preview LOD）。

### STYLE-001 StyleTemplate 向 StyleKit 演进

- 状态：已完成
- 任务级实施计划：[2026-07-18-task-style-001-stylekit-evolution-implementation-plan.md](2026-07-18-task-style-001-stylekit-evolution-implementation-plan.md)
- 目标：建立结构化材质槽位、家具集合、灯光 rig、装饰规则和可选增强配置；迁移当前风格模板且保持旧字段读取兼容。
- 前置：ASSET-001。
- 验证：相关 pytest 171 passed；ruff / OpenAPI drift / 微信 typecheck / `git diff --check` 通过；一次性库 Alembic `upgrade → downgrade 260718_design_asset → upgrade` 实库通过；含审核修复（SceneSpec StyleKit 完整性、prompt 同步保留 enabled/空字典、灯光拒绝布尔、实库迁移）。

### COMPILER-001 SceneCompiler 契约与 preview 场景

- 状态：已完成
- 任务级实施计划：[2026-07-18-task-compiler-001-scene-compiler-preview-implementation-plan.md](2026-07-18-task-compiler-001-scene-compiler-preview-implementation-plan.md)
- 目标：从 SceneSpec 编译稳定 preview GLB/manifest；小程序影子加载并与当前 Three.js 场景做墙、门窗、家具和相机对账。
- 前置：SCENE-002、ASSET-001、STYLE-001。
- 验证：自动化 / `validate:project` / migration roundtrip / 开发者工具及真机影子 / feature flag 回退均已通过。

### RENDER-001 确定性渲染器能力 spike

- 状态：已完成（GO；Blender 4.5.11 LTS EEVEE 为 RENDER-002 唯一首选）
- 任务级实施计划：[2026-07-19-task-render-001-deterministic-renderer-spike-implementation-plan.md](2026-07-19-task-render-001-deterministic-renderer-spike-implementation-plan.md)
- 决策报告：[render-001-renderer-decision.md](../../eval/results/render-001-renderer-decision.md)
- 补测记录：[render-001-extend-pbr-look.md](../../eval/results/render-001-extend-pbr-look.md) · [步骤 11 验证/审查修复记录](../../eval/results/render-001-step11-verification.md)
- 目标：使用同一 SceneSpec 比较至少两种可替换实现形态，验证结构、PBR 质量、G-buffer、时延、成本、并发、许可和部署复杂度；只做评测，不接正式流量。
- 前置：COMPILER-001、STYLE-001。
- 最终结论：[家具权威语义与变换重设计](../../eval/results/render-001-furniture-authority-redesign.md) 阶段 A 已落地，双候选 smoke 8/8、fresh 完整基准 formal 160/160、8 个组合重复性全绿；[最终双盲](../../eval/results/render-001-furniture-authority-blind-scores.md) Blender 4.40 PASS、Three.js 2.20 FAIL；Blender 综合 93.6/100，结论为 `GO`。

### RENDER-002 PBR 基础图生产管线

- 状态：已完成（2026-07-21，真实 Blender production smoke 与用户人工验收通过）
- 任务级实施计划：[RENDER-002 PBR 基础图生产管线实施计划](2026-07-20-task-render-002-pbr-base-production-pipeline-implementation-plan.md)
- 目标：接入选定 SceneRendererAdapter；产出 `pbr_base`、depth、normal、semantic、instance ID、protect mask 和 provenance manifest；扩展 attempt/asset 留痕。
- 前置：RENDER-001 评审通过（`GO`）。

### QUALITY-001 确定性结构与基础图质量闸

- 状态：已完成（2026-07-22，真实 Blender 与用户人工验收、全量回归均通过）
- 任务级实施计划：[QUALITY-001 确定性结构与基础图质量闸实施计划](2026-07-21-task-quality-001-deterministic-quality-gate-implementation-plan.md)
- 目标：完成编译前约束校验、SceneSpec/manifest 对账、PBR 解码/空白/曝光检查和结构夹具回归；基础图必须达到独立交付下限。
- 前置：RENDER-002。
- 完成结论：production pre/post hard gate、canonical quality report、`quality_check` attempt 与 candidate 准入已闭环；四个固定夹具和范围内负例通过，v4 卧室/客厅真实 Blender PASS，用户确认基础图可独立交付；全量 `1335 passed, 2 skipped`，SHADOW-001 解锁。

### SHADOW-001 新旧链双轨影子评测

- 状态：已完成（Shadow 工程储备范围；正式路由验收移交 ROLLOUT-001）
- 任务级实施计划：[SHADOW-001 新旧链双轨影子评测实施计划](2026-07-22-task-shadow-001-dual-pipeline-evaluation-implementation-plan.md)
- 目标：新增默认关闭的新 PBR 影子能力而不影响正式 AI 主链。工程实现已完成；统计型影子评测与准入结论均移出本次范围。正式 `ai | pbr` 路由与小程序验收由用户确认的 ROLLOUT-001 单开关方案承接。
- 前置：QUALITY-001。

### ROLLOUT-001 运营平台正式渲染链路开关

- 状态：进行中（步骤 6：微信开发者工具真实流程验收）
- 任务级实施计划：[ROLLOUT-001 运营平台正式渲染链路开关实施计划](2026-07-22-task-rollout-001-operator-toggle-implementation-plan.md)
- 目标：运营平台以单个租户级开关选择新建任务的正式结果链路（`ai | pbr`）；不做分桶。PBR 成功产出 selected，PBR 可恢复失败只回退一次旧 AI；小程序仍只展示一个结果。
- 前置：用户已明确授权替代原统计型 Shadow 准入；测试环境具备 PBR worker、Blender、对象存储与真实验收条件。

### ENHANCE-001 AI 受限增强

- 状态：未开始
- 任务级实施计划：待任务开始前创建
- 目标：建立 ImageEnhancerAdapter，传入 PBR 与 G-buffer/保护 mask；增加结构漂移校验和基础图自动回退；失败不改变成功任务为失败。
- 前置：ROLLOUT-001 稳定。

### RETIRE-001 旧 AI 主生成链退役

- 状态：未开始
- 任务级实施计划：待任务开始前创建
- 目标：根据正式评测和流量稳定性关闭旧链默认入口，清理重复的动态布局查询、几何 prompt 和目标态配置；保留审计需要的历史数据。
- 前置：ENHANCE-001 或经评审决定无需增强，且新链稳定达到门槛。

## 6. 验证矩阵

| 变更类型 | 必须验证 |
|---|---|
| SceneSpec 纯领域 | 受影响 pytest、ruff、canonical/hash 金标准、确定性重复运行 |
| 数据库 | model + migration + upgrade、相关 pytest、回滚风险说明 |
| API 契约 | OpenAPI 导出、client 生成、漂移检查、微信/管理端 typecheck |
| 小程序预览 | `typecheck:wechat`、lint、`validate:project`、`validate:ui`、真机视觉对账 |
| 资产/GLB | 尺寸、朝向、包围盒、LOD、许可证、缺失资产回退 |
| 渲染器 | 结构夹具、PBR/G-buffer、P95、成本、并发和超时恢复 |
| 灰度 | feature flag、双轨不扣额、selected 资产一致、回滚演练 |
| AI 增强 | 保护 mask、结构漂移、基础图回退、供应商失败隔离 |

## 7. 风险与控制

- 资产库建设周期长：先覆盖客厅/卧室和当前已有模型，缺失资产显式占位，不虚构真实商品。
- 前后端场景算法漂移：SceneSpec 统一语义，preview/render 共享资产 ID 与变换，建立金标准夹具。
- 渲染基础设施成本不确定：先通过适配器 spike 获取实测数据，再决定托管或自建。
- PBR 美观度初期可能弱于生成图：基础图先达交付下限，双轨评测后灰度，不提前切换。
- AI 增强破坏结构：保护 mask + G-buffer 对账，不通过直接选择基础图。
- 迁移期间数据分叉：RenderJob 绑定不可变 SceneSpecSnapshot，禁止 worker 运行时读取可变布局和风格。

## 8. 当前进度

- [x] 目标架构已确认并写入权威规格。
- [x] 总体迁移任务已拆分。
- [x] SCENE-001 任务级实施计划已创建。
- [x] SCENE-001 实现与验证。
- [x] SCENE-002 任务级实施计划已创建。
- [x] SCENE-002 实现与验证。
- [x] ASSET-001 任务级实施计划已创建。
- [x] ASSET-001 实现、审核修复与验证。
- [x] STYLE-001 任务级实施计划已创建。
- [x] STYLE-001 按任务级实施计划实现与验证。
- [x] COMPILER-001 任务级实施计划已创建并关联。
- [x] COMPILER-001 按任务级实施计划完成实现与自动化验证（步骤 1–10；步骤 11 自动化项通过）。
- [x] COMPILER-001 完成真机影子检查并标记已完成，指定 RENDER-001 为下一项。
- [x] RENDER-001 任务级实施计划已创建并确认；历史 EXTEND、审查修复、家具权威重设计、fresh 完整基准和最终双盲均已闭环。
- [x] RENDER-001 Blender 结构观感修复实现与 4/4 旧机械复验完成；后续用户验收证明家具闸不足，盲评包已作废。
- [x] RENDER-001 家具权威语义与变换重设计草案完成，并同步停止旧盲评。
- [x] RENDER-001 家具权威语义与变换重设计已确认。
- [x] RENDER-001 阶段 A：重建 canonical 资产、关系夹具、冻结矩阵和机械闸；双候选 smoke 8/8、fresh 完整基准 formal 160/160 与重复性硬闸通过，并生成全新盲评包。
- [x] RENDER-001 家具权威全新盲评：Blender 4.40 PASS、Three.js 2.20 FAIL；综合 Blender 93.6/100，最终 `GO`，RENDER-002 已解锁。
- [x] RENDER-002 任务级实施计划已创建并关联。
- [x] 用户/架构确认 RENDER-002 任务级实施计划后，按步骤 1 开始开发。
- [x] RENDER-002 步骤 1：冻结 production package/bundle/adapter 契约并补失败测试。
- [x] RENDER-002 第三轮审核整改：staged PBR 纹理、GLTF 基变换、camera-forward depth、semantic ID 映射、feature flag worker claim 和 PNG MIME 代码修复及受影响测试通过。
- [x] RENDER-002 第四轮审核整改：bundle validator 只验证 manifest 声明的家具实例；ceiling 纳入 structure ID 表；box mesh 24 顶点；物理 UV 平铺；semantic code 校验；ceiling_height_mm 独立字段。
- [x] RENDER-002 第五轮审核整改：Blender 节点查找改用 node.type；对象存储 hash 使用内存 bytes。
- [x] RENDER-002 第六轮审核整改：texture hash 映射修正；本地模式改为 --extract-only；packed ORM AO 保留。
- [x] RENDER-002 第七轮审核整改：默认模式强制对象存储；独立 AO 只读取 R 通道。
- [x] RENDER-002 第八轮审核整改：无 occlusionTexture 时不推断 AO。
- [x] RENDER-002 第九轮审核整改：冻结 glTF PBR factor（baseColorFactor/metallicFactor/roughnessFactor/normal scale/AO strength）；driver 使用 Math Multiply 节点。
- [x] RENDER-002 第十轮审核整改：AO 合成使用已乘 baseColorFactor 的底色输出。
- [x] RENDER-002 第十一轮审核整改：AO 绕过 baseColorFactor 修复确认。
- [x] RENDER-002 第十二轮审核整改：新增 PBR 因子提取单元测试。
- [x] RENDER-002 第十三轮审核整改：修复 Ruff F401；统一文档状态。
- [x] RENDER-002 第十四轮审核整改：新增 PBR 因子链路数据库测试；统一文档到第十四轮。
- [x] RENDER-002 第十五轮审核整改：重写 PBR 因子测试为真实回归测试（调用 promote_one）；补充总体迁移计划第四至十四轮摘要。
- [x] RENDER-002 第十六轮审核整改：修正计划记录中的测试数量（实际 1223 passed）；统一文档状态到第十六轮。
- [x] RENDER-002 第十七轮审核整改：新增可跳过 Blender 节点图回归测试（检测 Blender 二进制，验证 AO/metallic 节点连接）。
- [x] RENDER-002 第十八轮审核整改：重写 Blender 测试实际调用生产 _make_pbr_material（导入 blender_driver 模块，验证 AO Color1 连接和 metallic/roughness factor 节点）。
- [x] RENDER-002 第十九轮审核整改：完善 packed MR 测试验证四段节点连接；新增 normal_scale → NormalMap.Strength 生产节点测试。
- [x] RENDER-002 真实 Blender production smoke 与全量验收重跑：卧室/客厅固定样例六类输出、hash/provenance、家具可见性与残留进程检查通过；用户人工验收通过。
- [x] QUALITY-001 任务级实施计划已创建并关联。
- [x] 用户/架构确认 QUALITY-001 任务级实施计划并完成步骤 1–6、真实 Blender 与人工验收及全量收口。
- [x] SHADOW-001 任务级实施计划已创建并关联。
- [x] SHADOW-001 工程实现与自动化验证：完成 run/case、影子开关/独立队列、证据归集、管理端契约与失败隔离；全量 pytest 1472 passed、9 skipped，10 项既有环境失败已记录。
- [x] SHADOW-001 原上线前单租户回归烟测移入 ROLLOUT-001 的正式 `ai | pbr` 路由验收，避免重复验收。
