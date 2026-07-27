# AI-RENDER-500 阶段 C：针对性重试、局部修复与候选裁决实施计划

状态: 阶段 C 准入进行中，生产启用阻塞（2026-07-27；candidate-first 工程链、真实 calibration、双盲定稿与揭盲评分已完成；全局重生成未观察到正收益，需修正后重跑 calibration，正式结论仍为 EXTEND）

任务编号：AI-RENDER-500

任务名称：阶段 C 针对性重试、局部修复与候选裁决

上位规格：[AI 唯一生产渲染链优化设计](../specs/2026-07-24-ai-only-production-rendering-design.md)

详细设计：[阶段 C：针对性重试、局部修复与候选裁决设计](../specs/2026-07-26-ai-render-stage-c-retry-local-repair-design.md)

前置任务：

- [AI-RENDER-200 阶段 A](2026-07-24-task-ai-render-200-contract-input-correctness-implementation-plan.md)
- [AI-RENDER-300 阶段 B1](2026-07-26-task-ai-render-300-evaluation-q0-q2-implementation-plan.md)
- [AI-RENDER-400 阶段 B2](2026-07-26-task-ai-render-400-q3-semantic-quality-implementation-plan.md)

## 1. 目标

在不启用 PBR/Blender/Liblib 回退的前提下，把阶段 B 的质量报告接入一个有限、可审计、可复算的自动恢复闭环：

```text
候选 A
  -> Q0-Q3
  -> 接受 A / 单 bbox 修复 B / 一次全局重生成 A2
  -> A/B/A2 比较
  -> 选择唯一可交付候选或稳定失败
```

阶段 C 的工程实现与生产启用分离：

- C1-C8 可以在 B2 正式人工准入前开发和验证。
- 所有新增动作默认 `off`，随后只进入 `plan_only`。
- 真实 `execute` 可以在固定评测集开发验证，但生产启用必须同时取得 B2 `GO` 和阶段 C `GO`。

## 2. 实施原则

1. 严格按 C1-C9 顺序推进，每次只执行一个任务。
2. 每个任务开始前先把本计划中的对应状态改为 `进行中`。
3. 每个任务完成后立即运行该任务验证并更新状态，不在最后集中补写。
4. 任务若需偏离详细设计，先更新设计和本计划，再修改代码。
5. 数据库、API 或共享契约变更必须同步 model、migration、schema、OpenAPI、client 和受影响前端。
6. 不手工修改生成的 API client。
7. 默认模式始终为 `off`；任何测试不得隐式开启生产 `execute`。
8. 不扩展旧 `_maybe_refine()`，不添加 PBR 回退。
9. 不把 B2 的 `EXTEND` 结论伪装为质量硬闸准入。
10. 每个付费调用必须具备 write-ahead、输入 hash、价格快照和恢复测试。

## 3. 总体交付物

### 3.1 代码

- 恢复策略、区域、决策和比较报告契约。
- `render_recovery_decisions` model、migration 和 repository/service。
- `edit_comparison` 质量报告类型。
- 候选质量评测服务和 candidate-first pipeline。
- issue 到 action 的确定性规划器。
- 单对象 bbox 区域构建器。
- 结构化 repair 供应商请求。
- 保护区与 A/B 比较器。
- 自动恢复预算、deadline、幂等和 fencing。
- 全局重生成与合格备用模型切换。
- 最终候选选择和完整 provenance。
- 管理端恢复模式与只读观测字段。
- 评测脚本、固定集、准入记录和运维手册。

### 3.2 文档

- 本实施计划的逐项状态。
- 详细设计中的实装偏差。
- OpenAPI 和配置说明。
- 阶段 C 固定评测集说明。
- plan_only 观测报告。
- 阶段 C 准入记录。
- 生产启用与回退 runbook。

## 4. 影响模块

### 4.1 后端

预计影响：

```text
apps/api/app/core/config.py
apps/api/app/core/runtime_config.py
apps/api/app/db/models.py
apps/api/app/domains/admin/
apps/api/app/domains/rendering/
apps/api/app/integrations/ai_render/
apps/api/app/workers/
apps/api/alembic/versions/
apps/api/eval/
apps/api/scripts/
apps/api/tests/
```

建议新增模块：

```text
apps/api/app/domains/rendering/recovery_contracts.py
apps/api/app/domains/rendering/recovery_policy.py
apps/api/app/domains/rendering/recovery_planner.py
apps/api/app/domains/rendering/recovery_service.py
apps/api/app/domains/rendering/repair_region.py
apps/api/app/domains/rendering/edit_comparison.py
apps/api/app/domains/rendering/candidate_quality.py
apps/api/app/domains/rendering/candidate_selection.py
```

最终文件名应服从实现时的领域边界，禁止把所有逻辑堆入 `pipeline.py`。

### 4.2 前端与契约

如果管理端开放配置或观测：

```text
apps/admin-web/
packages/api-client/openapi.json
packages/api-client/src/generated/
packages/shared-contracts/
```

微信小程序不新增恢复操作入口；只复用现有渲染中、成功和失败状态。若失败码映射需要变化，应同步小程序服务层和展示测试。

### 4.3 数据库

预计包含：

- 新表 `render_recovery_decisions` 和报告关联表 `render_recovery_decision_reports`。
- `render_quality_reports.report_type` 支持 `edit_comparison`。
- `RenderAsset.variant` 默认从 `ai_enhanced` 切换为 `ai_primary`，并清理本地历史值。
- attempt type writer 从 `refine` 切换为 `repair`；字段本身若为字符串则不新增枚举迁移。

实施时必须先核实现有约束和 migration head，不能按文档猜测数据库状态。

## 5. 任务分解

## C1：契约、配置与决策矩阵

状态: 已完成（2026-07-26；42 项定向测试、1897 项后端全量测试、Ruff、OpenAPI/client 与管理端 typecheck 通过）

任务级实施计划: [AI-RENDER-500 C1 恢复契约、配置与决策矩阵实施计划](2026-07-26-task-ai-render-500-c1-recovery-contracts-implementation-plan.md)

目标：冻结阶段 C 的 schema、能力边界、错误码和纯函数决策规则，不调用供应商。

### 开发步骤

- [x] 新增 `RecoveryPolicyV1`，实现 `off`、`plan_only`、`execute` 校验。
- [x] 新增质量准入快照字段，冻结 decision、准入记录 hash、Q3 policy hash 和质量模型配置 hash。
- [x] 新增 `RepairRegionV1`、`RecoveryDecisionV1`、`EditComparisonReportV1`。
- [x] 冻结 canonical JSON 与 hash 规则并添加 golden fixture。
- [x] 扩展稳定错误码和 action/reason code。
- [x] 动作枚举不得包含 `RETRY_PROVIDER`；rate limit 恢复固定为同 attempt transport 行为。
- [x] 实现 issue code 分类和动作优先级纯函数。
- [x] 实现 Q3 unknown、预算耗尽、能力缺失和多 issue 组合规则。
- [x] 把恢复策略纳入 render job renderer config snapshot。
- [x] `execute` preflight 强制检查 Q3 准入、价格、模型能力和旧 refiner 互斥。
- [x] 更新 `.env.example`、管理端 schema 和配置测试；默认 `off`。
- [x] 实现与已确认详细设计一致，无需更新设计差异。

### 关键测试

- [x] 同输入、同策略 decision hash 100% 稳定。
- [x] `mode` 进入 decision canonical/hash，`plan_only` 与 `execute` 不得幂等合并。
- [x] 浮点、键顺序和列表顺序规范化测试。
- [x] issue 组合全矩阵参数化测试。
- [x] `EXTEND` 状态下生产 `execute` 被拒绝。
- [x] 准入记录、Q3 policy 或模型配置任一 hash 漂移时 `execute` 被拒绝。
- [x] mask/seed 不得出现在可执行修复配置。
- [x] 旧 refiner 开启时 `execute` 硬失败。
- [x] runtime config 修改不影响已冻结 job。

### 验证命令

```sh
cd apps/api
uv run pytest tests/domains/rendering -k "recovery or config_freeze or error_code"
uv run pytest tests/api/test_admin_config_routes.py
uv run pytest
uv run ruff check app tests
```

### 退出条件

- [x] 契约、配置和决策矩阵已实现。
- [x] 无数据库和供应商调用。
- [x] 默认链路行为无变化。
- [x] 本任务状态与主计划已更新。

## C2：恢复决策持久化与候选生命周期

状态: 已完成（2026-07-26；迁移、51 项聚焦回归、1899 项后端全量回归与 Ruff 通过）

任务级实施计划: [AI-RENDER-500 C2 恢复决策持久化与候选生命周期实施计划](2026-07-26-task-ai-render-500-c2-decision-candidate-lifecycle-implementation-plan.md)

目标：建立 insert-only 决策证据、候选资产状态和 candidate 质量评测入口。

### 开发步骤

- [x] 新增 `render_recovery_decisions` SQLAlchemy model。
- [x] 新增 `render_recovery_decision_reports` 关联 model，禁止只用 JSON 保存报告引用。
- [x] 新增 Alembic migration，明确 FK、唯一约束和 `ON DELETE RESTRICT`。
- [x] 实现 decision repository/service 和 insert-only 约束。
- [x] `edit_comparison` 契约保持由 C4 接入质量报告；C2 不提前写入未生成的报告。
- [x] 把新生成资产 variant 切换为 `ai_primary`。
- [x] 新增 `ai_repaired` variant 语义，实际 writer 留待 C3 repair。
- [x] 不再由新 writer 写入 `ai_enhanced`。
- [x] 提供显式 candidate 资产质量评测入口。
- [x] 保持 `off/plan_only` 的 selected 行为不变。
- [x] 候选报告复用既有幂等键和 provenance。

### 关键测试

- [ ] migration upgrade 成功。
- [ ] decision 不可更新和不可级联删除。
- [ ] 相同 decision input 幂等命中。
- [ ] candidate 可评测且不自动 selected。
- [ ] selected-only 旧流程在 `off` 下无回归。
- [ ] 质量报告重复任务不重复写。
- [ ] 租户隔离和 FK 约束测试。

### 验证命令

```sh
cd apps/api
uv run alembic upgrade head
uv run pytest tests/domains/rendering/test_quality_persistence.py
uv run pytest tests/domains/rendering -k "candidate or recovery_decision or render_asset"
uv run ruff check app tests
```

### 退出条件

- [ ] 决策表、候选评测和新 variant 可用。
- [ ] `off` 模式仍保持阶段 B 行为。
- [ ] schema 与 migration 一致。
- [ ] 本任务状态与主计划已更新。

## C3：单对象 bbox 区域与结构化 repair 请求

状态: 已完成（2026-07-26；60 项定向测试、13 项新增 repair 单元测试与 Ruff 通过）

任务级实施计划: [AI-RENDER-500 C3 单对象 bbox 区域与结构化 repair 请求实施计划](2026-07-26-task-ai-render-500-c3-bbox-repair-request-implementation-plan.md)

目标：从实例图和结构 issue 生成确定性的单对象 bbox，并构造经过能力校验的修复请求。

### 开发步骤

- [ ] 实现 expected object ID 到实例图 bbox 的绑定。
- [ ] 将 normalized bbox 锚定源候选实际解码画布，并把 coordinate space、源 content hash、宽高和转换版本纳入 region hash。
- [ ] 实现 expected/observed bbox 并集、padding、clamp、取整和最小/最大区域校验。
- [ ] 实现主要开口和保护结构交叠检查。
- [ ] 生成 `RepairRegionV1` 和 `region_hash`。
- [ ] 将业务层自由编辑参数替换为类型化 repair request。
- [ ] 在 Ali 适配器边界转换为供应商三层 `bbox_list`。
- [ ] 明确不发送 mask 和 seed。
- [ ] 实现版本化局部修复中文 Prompt。
- [ ] 冻结 repair 模型配置、价格、超时和能力快照。
- [ ] 为过小、过大、多对象、低置信度和无实例 bbox 返回稳定错误码。

### 关键测试

- [ ] 逻辑画布、控制图画布和 2048 级源候选画布之间的坐标转换、边界、取整和 padding golden。
- [ ] 单对象 payload 精确等于 spike 已验证格式。
- [ ] 多对象和 unsafe region 不调用供应商。
- [ ] 请求中没有 mask、seed 和实例图。
- [ ] Prompt 不拼接 VLM 自由文本。
- [ ] repair input hash 覆盖源资产、region、Prompt 和模型配置。

### 验证命令

```sh
cd apps/api
uv run pytest tests/domains/rendering -k "repair_region or instance_map"
uv run pytest tests/integrations -k "bbox or repair or ali_multimodal"
uv run ruff check app tests
```

### 退出条件

- [ ] 单对象区域和供应商请求契约稳定。
- [ ] 仅完成请求构造测试，不接生产 pipeline。
- [ ] 本任务状态与主计划已更新。

## C4：保护区与 A/B 比较硬闸

状态: 已完成（2026-07-26；16 项定向测试、15 项新增 edit_comparison 测试与 Ruff 通过）

任务级实施计划: [AI-RENDER-500 C4 保护区与 A/B 比较硬闸实施计划](2026-07-26-task-ai-render-500-c4-protected-region-comparison-implementation-plan.md)

目标：实现不依赖供应商承诺的保护区漂移检测和 `edit_comparison` 审计报告。

### 开发步骤

- [ ] 实现保护区、修复区和 uncertain boundary band。
- [ ] 按 `EditComparisonMetricsV1` 固定 EXIF/RGB 预处理、禁止隐式 resize/crop/配准。
- [ ] 实现画布、尺寸、裁剪和解码校验。
- [ ] 实现保护区像素变化和边缘漂移指标。
- [ ] 实现主要开口和墙体轮廓比较。
- [ ] 复跑触发修复的同版本 Q2/Q3 检测器，形成 `target_region_improvement`。
- [ ] 接入候选 B 的 Q1-Q3 复评。
- [ ] 实现目标 issue 改善和新增严重 issue 比较。
- [ ] 生成 `EditComparisonReportV1`。
- [ ] 实现四态裁决。
- [ ] 把阈值放入冻结质量配置，不硬编码。
- [ ] 建立人工构造的漂移、无漂移、局部改善和不确定 fixture。

### 关键测试

- [ ] bbox 内修改且外部不变时通过确定性保护层。
- [ ] bbox 外家具、墙体或开口变化时拒绝。
- [ ] 尺寸、裁剪或 FOV 代理变化时拒绝。
- [ ] 目标未改善时拒绝。
- [ ] Q3 unavailable 时返回 uncertain，不冒充 accepted。
- [ ] `EDIT_UNCERTAIN` 且 A 可交付时默认选择 A；A 自身未通过硬闸时进入剩余全局重试或失败，不得绕过门槛。
- [ ] report hash 可复算、重复写幂等。

### 验证命令

```sh
cd apps/api
uv run pytest tests/domains/rendering -k "edit_comparison or protected_region"
uv run pytest tests/domains/rendering/test_quality_persistence.py
uv run ruff check app tests
```

### 退出条件

- [ ] 漂移硬闸和比较报告已实现。
- [ ] B 硬漂移被选择的测试比例为 0。
- [ ] 本任务状态与主计划已更新。

## C5：`plan_only` 恢复编排

状态: 已完成（2026-07-26；6 项编排测试、34 项质量 worker 集成回归与 Ruff 通过）

任务级实施计划: [AI-RENDER-500 C5 plan_only 恢复编排实施计划](2026-07-26-task-ai-render-500-c5-plan-only-orchestration-implementation-plan.md)

目标：在真实阶段 B 报告之后自动生成恢复决策和预计成本，但不调用额外模型。

### 开发步骤

- [ ] 在质量任务完成后触发恢复规划。
- [ ] 使用报告 hash、候选 hash、策略和预算状态建立 decision input hash。
- [ ] decision canonical/hash 明确包含 mode，验证同一报告的 plan_only/execute 决策相互隔离。
- [ ] 保存 `RecoveryDecisionV1`。
- [ ] 保存 projected cost、调用次数、目标对象和 bbox。
- [ ] 对重复 outbox、重复 worker 和乱序报告做幂等处理。
- [ ] 对缺失报告、Q3 unknown 和损坏快照写 `DEFER` 或稳定失败证据。
- [ ] 增加 plan_only 指标和结构化日志。
- [ ] 管理端增加只读决策详情，不提供用户侧动作按钮。
- [ ] 验证 plan_only 不创建 generation/repair attempt。

### 关键测试

- [ ] 重复任务只产生一条 decision。
- [ ] plan_only 的供应商额外调用数为 0。
- [ ] selected 和 scene 状态不被修改。
- [ ] 所有 action 均能追溯源报告。
- [ ] 预计成本缺失时显式标记，不猜测。
- [ ] outbox 失败可恢复。

### 验证命令

```sh
cd apps/api
uv run pytest tests/workers -k "quality or recovery"
uv run pytest tests/domains/rendering -k "plan_only or recovery"
uv run pytest tests/api -k "recovery or render"
uv run ruff check app tests
npm run typecheck:admin
```

### 退出条件

- [ ] plan_only 在本地真实链路可运行。
- [ ] 不增加任何付费 generation/repair 调用。
- [ ] 形成首份动作分布样本。
- [ ] 本任务状态与主计划已更新。

## C6：candidate-first `execute` 编排与局部修复

状态: 功能完成（2026-07-27；编排核心与 candidate-first pipeline 分流均已接入；真实 fixed-set 证据属 C9 准入）

任务级实施计划: [AI-RENDER-500 C6-C8 execute 编排实施计划](2026-07-26-task-ai-render-500-c6-c8-execute-orchestration-implementation-plan.md)

目标：接入受准入开关保护的候选优先 pipeline，执行最多一次局部修复。

### 开发步骤

- [ ] generation A 先保存为 candidate。
- [ ] pipeline 同步执行 A 的候选质量评测。
- [ ] 生成并持久化 execute decision。
- [ ] 通过 write-ahead `repair` attempt 发起一次局部修复。
- [ ] 保存 B 为 `ai_repaired` candidate。
- [ ] 对 B 生成完整质量报告和 edit comparison。
- [ ] 实现 B accepted、B drift、B quality failed 和 uncertain 分支。
- [ ] B comparison uncertain 且 A 可交付时默认选择 A；A 不可交付时不得选择 A 或进行二次 repair。
- [ ] 保持 scene claim 心跳并对所有写操作 fencing。
- [ ] 实现 repair receipt、下载恢复、事务 rollback 和重复任务恢复。
- [ ] 强制旧 refiner 与 execute 互斥。
- [ ] 固定评测环境允许 execute，生产配置仍保持禁止。

### 关键测试

- [ ] 每个 repair 先有 committed attempt。
- [ ] 崩溃恢复不重复付费调用。
- [ ] B accepted 才能参与最终选择。
- [ ] B drift 时优先回到可交付 A，否则进入全局分支或失败。
- [ ] 失去 claim 的 worker 不能提交 B 或 selected。
- [ ] repair 达上限后不再调用。
- [ ] Q3 unknown 不触发付费 repair。

### 验证命令

```sh
cd apps/api
uv run pytest tests/domains/rendering -k "pipeline and (candidate or repair or recovery)"
uv run pytest tests/workers -k "render and recovery"
uv run pytest tests/integrations -k "repair"
uv run ruff check app tests
```

### 退出条件

- [ ] 固定环境中的单 bbox 修复闭环可运行。
- [ ] 生产默认仍为 off 或 plan_only。
- [ ] 付费调用、fencing 和恢复测试通过。
- [ ] 本任务状态与主计划已更新。

## C7：全局重生成、备用模型与预算

状态: 功能完成（2026-07-27；预算计数、备用模型决策路径与 A2/备用调用均已接入；真实 fixed-set 证据属 C9 准入）

任务级实施计划: [AI-RENDER-500 C6-C8 execute 编排实施计划](2026-07-26-task-ai-render-500-c6-c8-execute-orchestration-implementation-plan.md)

目标：实现最多一次全局重生成、合格备用模型切换和统一成本/deadline 硬上限。

### 开发步骤

- [ ] 实现 generation attempt 总数计算。
- [ ] 实现版本化 Prompt/control delta，确保 input hash 实质变化。
- [ ] 接入最多一次 A2 全局重生成。
- [ ] 对 A2 执行完整 Q0-Q3。
- [ ] 实现同 attempt rate-limit 指数退避/jitter 与业务重生成的次数隔离，不新增 planner retry action 或独立业务 attempt。
- [ ] 实现 committed/projected cost 和 deadline 检查。
- [ ] 配置合格备用模型前保持 `backup_model_unavailable`。
- [ ] 若启用备用模型，先补真实 spike、能力快照和固定集准入证据。
- [ ] 实现主/备切换的 provenance 和指标。
- [ ] 验证无 seed 伪差异。

### 关键测试

- [ ] generation 总数永不超过 2。
- [ ] 相同输入和相同模型不产生第二次业务调用。
- [ ] 预算、价格或 deadline 不满足时调用数为 0。
- [ ] 备用模型不合格时不隐式切换。
- [ ] A2 仍需完整质量闸。
- [ ] 同 attempt provider 恢复不错误占用 generation attempt，且只受冻结 timeout 和场景总 deadline 限制。

### 验证命令

```sh
cd apps/api
uv run pytest tests/domains/rendering -k "global_retry or backup_model or recovery_budget"
uv run pytest tests/workers -k "render and retry"
uv run pytest tests/integrations -k "fallback or retry"
uv run ruff check app tests
```

### 退出条件

- [ ] 全局重生成和预算闭环完成。
- [ ] 备用模型只有在有真实准入证据时可用。
- [ ] 本任务状态与主计划已更新。

## C8：最终候选裁决、API 与端到端状态

状态: 功能完成（2026-07-27；候选排序、决策契约与唯一 selected fencing 事务均已接入；真实 fixed-set 证据属 C9 准入）

任务级实施计划: [AI-RENDER-500 C6-C8 execute 编排实施计划](2026-07-26-task-ai-render-500-c6-c8-execute-orchestration-implementation-plan.md)

目标：完成唯一 selected 事务、完整 provenance、终态语义和前后端契约同步。

### 开发步骤

- [ ] 实现 A/B/A2 候选排序，以及 primary 评测 UNKNOWN 或候选仍无法排序时的稳定失败。
- [ ] `EDIT_UNCERTAIN` 且 A 可交付时按上位规格选择 A；A 自身 hard fail 或 primary 评测 UNKNOWN 时按冻结规则进入重试/defer/终态失败。
- [ ] 在单个 fencing 事务中选择唯一 selected、拒绝其他候选、更新 scene/job、写 provenance 和创建 outbox。
- [ ] 若无法合并现有两事务窗口，先实现持久化 commit intent，并用故障注入证明所有中间态可重入。
- [ ] 写入完整 attempt/report/decision/comparison provenance。
- [ ] 更新 scene/job 完成与失败聚合。
- [ ] 明确自动失败后的用户手动重试语义。
- [ ] 明确重试窗口关闭条件，并保持现有 quota 扣减和冲正语义不变。
- [ ] 保持“不回退 AI 旧链/PBR”。
- [ ] 同步 API schema、OpenAPI、generated client。
- [ ] 同步管理端观测页和小程序失败码映射。
- [ ] 增加结构化事件、指标和告警。
- [ ] 编写生产启用与回退 runbook。

### 关键测试

- [ ] 同场景最多一个 selected。
- [ ] 所有失败分支无 selected。
- [ ] selected provenance 完整率 100%。
- [ ] 重复最终裁决幂等。
- [ ] claim 过期不能覆盖新 worker 结果。
- [ ] scene 完成但无 selected、selected 已写但 scene 仍运行、outbox 重复等中间态均可恢复或被原子事务消除。
- [ ] 重试窗口未关闭或仍有可恢复 attempt/candidate 时不得冲正；终态失败且无可交付 selected 时仅允许一次幂等冲正。
- [ ] 小程序不出现自动开始渲染或无限 0% 回归。
- [ ] PBR/旧 refiner 调用数为 0。
- [ ] OpenAPI 漂移检查通过。

### 验证命令

```sh
cd apps/api
uv run pytest
uv run ruff check .
uv run python scripts/export_openapi.py
cd ../..
npm --workspace packages/api-client run generate
npm --workspace packages/api-client run typecheck
npm --workspace packages/shared-contracts run typecheck
npm run check:openapi-drift
npm run typecheck:admin
npm run typecheck:wechat
```

### 退出条件

- [ ] 端到端状态机和 API 契约完成。
- [ ] 后端全量测试、ruff 和前端 typecheck 通过。
- [ ] runbook 完成。
- [ ] 本任务状态与主计划已更新。

## C9：固定评测、准入与生产切换决定

状态: 功能完成、公开生产阻塞（2026-07-27；真实 calibration、双盲定稿、揭盲评分、逐例归因和 C9-R1 离线保守回放已完成，阶段 C 仍为 `EXTEND`。C9-R1 内部演练门为 `PASS`，允许继续 D6-A，并为专用内部租户 D6-B 做准备，但继续阻塞 holdout、扩大灰度和真实用户自动交付）

任务级实施计划: [AI-RENDER-500 C9 Calibration 失败归因与 Holdout 门禁实施计划](2026-07-27-task-ai-render-500-c9-calibration-failure-audit-holdout-gate-implementation-plan.md)

C9-R1 任务级实施计划: [AI-RENDER-500 C9-R1 Q3 离线保守回放实施计划](2026-07-27-task-ai-render-500-c9-r1-offline-q3-conservative-replay-implementation-plan.md)

前置任务级实施计划: [AI-RENDER-500 C9 Calibration 揭盲评分实施计划](2026-07-27-task-ai-render-500-c9-calibration-reveal-scoring-implementation-plan.md)、[AI-RENDER-500 C9 Calibration 双盲标注与仲裁工具实施计划](2026-07-27-task-ai-render-500-c9-calibration-blind-annotation-tool-implementation-plan.md)、[AI-RENDER-500 C9 真实 Calibration Fixed-Set 执行计划](2026-07-27-task-ai-render-500-c9-calibration-execute-implementation-plan.md)、[AI-RENDER-500 C9 Calibration/Holdout 执行分层门禁实施计划](2026-07-27-task-ai-render-500-c9-split-execution-gate-implementation-plan.md)、[AI-RENDER-500 C9 Execute 固定集 Runner 与盲评包实施计划](2026-07-27-task-ai-render-500-c9-execute-runner-blind-package-implementation-plan.md)、[AI-RENDER-500 C9 恢复固定评测集与盲评契约冻结实施计划](2026-07-27-task-ai-render-500-c9-recovery-eval-freeze-implementation-plan.md)、[AI-RENDER-500 C9 Pilot Execute 准入评测准备实施计划](2026-07-27-task-ai-render-500-c9-pilot-execute-preparation-implementation-plan.md)

准入记录: [AI-RENDER-500 阶段 C 恢复准入记录](2026-07-26-ai-render-500-stage-c-admission-record.md)

目标：用真实候选和人工标签证明阶段 C 的收益、保真、成本和时延，形成正式 `GO`、`EXTEND` 或 `NO-GO`。

### 尽快上线受控演练调整（2026-07-27）

- 阶段 C `EXTEND` 继续阻塞正式 holdout、普通租户生产 `execute` 和真实用户自动交付。
- D4-D5、D6 自动化验收不再等待阶段 C `GO`。
- 新增 C9-R1 最小任务：优先回放既有 Q3 报告和人工终值；只有 Prompt/模型变化才复用
  现有 63 张 panel 重跑 quality VLM，不重新生成装修图片、不新增人工标签。
- C9-R1 通过后可由 AI-RENDER-600 D6-B 在专用内部租户运行小批量 `execute`；逐输出人工
  确认、限制任务数/成本/deadline，并可立即切回 `plan_only/off`。
- 内部演练不是生产质量准入，不得生成 `READY_FOR_HOLDOUT`、阶段 C `GO` 或扩大租户范围。
- 完整链路稳定后只运行一次新 calibration；达标后冻结配置并一次性运行 holdout。

### C9-R1 离线回放结果（2026-07-27）

- [x] 使用冻结 audit 的 39 条输出/63 张 panel 完成纯离线复算；未新增 generation、
  quality VLM 或人工标签。
- [x] 冻结 `internal-rehearsal-conservative-v1`：8 条干净主图建议自动接受，31 条进入
  人工复核，0 条稳定失败，0 条全局重生成。
- [x] 15 个已知 Q3 false positive 自动选择数为 0，22 个已知 Q3 false negative 自动
  失败数为 0；24 次无人工收益的全局重生成全部被抑制。
- [x] 内部演练门为 `PASS`，但阶段 C 仍为 `EXTEND`，`ready_for_holdout=false`。
- [x] 任务级实施计划与证据：
  [AI-RENDER-500 C9-R1 Q3 离线保守回放实施计划](2026-07-27-task-ai-render-500-c9-r1-offline-q3-conservative-replay-implementation-plan.md)。

### 开发步骤

- [x] 冻结阶段 C 恢复评测集和人工标注 schema。
- [x] 复用阶段 B 的 manifest/schema/annotations/scoring 基础设施，不另建不兼容评测体系。
- [x] 保持户型族 calibration/holdout 隔离、双评分员加仲裁和独立 generation 输出分母。
- [x] 强制 runner 按 calibration（39 输出）和 holdout（15 输出）分层执行；calibration 仲裁与配置冻结前不得运行 holdout。
- [ ] 覆盖详细设计第 16 节全部问题组和对抗样本。
- [x] 运行纯决策、plan_only 和真实 execute 三层评测。
- [x] 统计现有样本的 action、人工可交付率和最终选图正确率；repair 与漂移因样本缺失保持不可判定。
- [x] 统计增量成本下界、调用数、P50/P95 和无结果率；12 个 generation usage 缺失保持 unknown。
- [x] 对误触发、误接受 B、误失败和 unknown 做逐例裁决。
- [x] 确认 B2 准入状态为 `GO`；阶段 C 当前为 `EXTEND`。
- [x] 形成阶段 C 准入记录。
- [x] 根据证据给出 `EXTEND`。
- [ ] 只有双 `GO` 才执行生产模式切换。

### 关键验证

- [ ] decision hash 稳定率 100%。
- [ ] 禁止动作误执行为 0。
- [ ] 漂移 B 被选择为 0。
- [ ] 重复付费调用为 0。
- [ ] provenance 完整率 100%。
- [ ] 统计分母、样本量、置信区间和人工分歧均有记录。
- [ ] 成本和 P95 与冻结产品门槛对账。

### 验证命令

具体命令由 C9 开始前根据实际 eval 脚本补入本计划；未冻结命令、样本和人工标签前不得勾选。

### 退出条件

- [x] 阶段 C 准入记录完成。
- [x] `EXTEND` 决策有证据。
- [x] 未 `GO` 时普通租户保持 `off/plan_only`；专用内部租户只按 D6-B 边界短时演练。
- [ ] 双 `GO` 时生产切换已按 runbook 验证。
- [ ] 主计划和规格索引状态已更新。

## 6. 跨任务验证矩阵

| 风险 | C1 | C2 | C3 | C4 | C5 | C6 | C7 | C8 | C9 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 契约/hash 漂移 | 主 | 辅 | 主 | 主 | 主 | 辅 | 辅 | 辅 | 验收 |
| DB 审计/迁移 |  | 主 |  | 辅 | 辅 | 辅 | 辅 | 主 | 验收 |
| bbox 安全 | 辅 |  | 主 | 主 | 观测 | 主 |  | 辅 | 验收 |
| 保护区漂移 |  |  | 辅 | 主 | 观测 | 主 | 辅 | 主 | 验收 |
| 重复付费 | 辅 | 辅 |  |  | 辅 | 主 | 主 | 主 | 验收 |
| claim/fencing |  | 辅 |  |  | 辅 | 主 | 主 | 主 | 验收 |
| 成本/时延 | 主 |  | 辅 |  | 观测 | 主 | 主 | 主 | 验收 |
| 质量误触发 | 主 |  | 辅 | 主 | 主 | 主 | 主 | 主 | 验收 |
| 旧链回退 | 主 |  |  |  | 辅 | 主 | 主 | 主 | 验收 |

## 7. 文档同步规则

每完成一个任务，立即同步：

1. 本文对应任务的 `状态` 和 checklist。
2. [MVP 主实施计划](2026-05-02-ai-interior-platform-mvp-implementation-plan.md) 中 AI-RENDER-500 状态。
3. [规格索引](../specs/README.md) 中阶段 C 状态。
4. 如实现偏离设计，同步更新[阶段 C 详细设计](../specs/2026-07-26-ai-render-stage-c-retry-local-repair-design.md)。
5. 数据库/API 契约变更时同步 migration、OpenAPI 和生成 client 的验证记录。

任务部分完成时只能勾选已实现且已验证的步骤，禁止提前勾选后续任务。

## 8. 总体验证

AI-RENDER-500 工程完成前至少执行：

```sh
cd apps/api
uv run alembic upgrade head
uv run pytest
uv run ruff check .
uv run python scripts/export_openapi.py
cd ../..
npm --workspace packages/api-client run generate
npm --workspace packages/api-client run typecheck
npm --workspace packages/shared-contracts run typecheck
npm run check:openapi-drift
npm run typecheck:admin
npm run typecheck:wechat
```

涉及管理端列表或配置页时追加：

```sh
npm run lint:admin
npm --workspace apps/admin-web run validate:ui
```

涉及小程序展示变更时追加：

```sh
npm run lint:wechat
npm --workspace apps/wechat-miniapp run validate:project
npm --workspace apps/wechat-miniapp run validate:ui
```

## 9. 完成定义

### 9.1 工程完成

- [ ] C1-C8 全部完成并通过验证。
- [ ] 默认模式仍为 `off` 或经批准的 `plan_only`。
- [ ] 不存在 PBR/旧 refiner 隐式回退。
- [ ] 迁移、OpenAPI、client 和前端契约一致。
- [ ] 运维 runbook 和可观测性完整。

### 9.2 生产完成

- [ ] C9 完成。
- [ ] B2 正式准入为 `GO`。
- [ ] 阶段 C 正式准入为 `GO`。
- [ ] 生产灰度和回退演练通过。
- [ ] 最终模式切换有审批和配置审计记录。

工程完成不等于生产完成。B2 或 C9 未 `GO` 时，AI-RENDER-500 必须标记为“功能完成，生产启用阻塞”，不能标记为生产已完成。

“生产启用阻塞”不再阻塞专用内部租户的受控演练。内部演练必须由 AI-RENDER-600 D6-B
承接，且不能改变本节生产完成判定。

## 10. 第一轮设计审核处置

2026-07-26 第一轮审核提出的 2 个 P1、5 个 P2 和可在设计期固化的 P3 已全部回写：

- [x] `EDIT_UNCERTAIN` 对齐并澄清上位规格：A 可交付时默认选择 A，A hard fail 时不得绕过门槛。
- [x] 删除 planner `RETRY_PROVIDER` 和独立 provider retry 次数字段。
- [x] 错误码、能力字段和 Liblib 现状对齐真实代码。
- [x] bbox 坐标锚定源候选实际画布，decision hash 明确包含 mode。
- [x] 区分 B1 已实现与 B2 `EXTEND` 依赖。
- [x] 补齐 quota 冲正窗口和最终裁决原子性。
- [x] 阶段 C 评测复用 B1 基础设施、户型族隔离和双评分员仲裁。
- [x] 冻结 `EditComparisonMetricsV1` 实现边界。
- [x] C1 增加后端全量 pytest。

相邻的 B2 线框泄漏 hard check 删除风险不属于 AI-RENDER-500 实现范围，必须在 B2 合并或 C1 开始前单独裁决。

## 11. 下一步

下一轮只启动 **C3：单对象 bbox 区域与结构化 repair 请求**。C3 完成、验证并更新文档状态后，才进入 C4。
