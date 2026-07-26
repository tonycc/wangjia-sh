# AI-RENDER-400：阶段 B2 Q3 结构语义质量实施计划

> 任务编号：AI-RENDER-400（对应权威设计 §18「阶段 B2」）
> 实施方案：[阶段 B：AI 渲染质量评测与结构语义裁决设计](../specs/2026-07-26-ai-render-stage-b-quality-evaluation-design.md)
> 上位设计：[AI 唯一生产渲染链优化设计](../specs/2026-07-24-ai-only-production-rendering-design.md)
> 前置：[AI-RENDER-300](2026-07-26-task-ai-render-300-evaluation-q0-q2-implementation-plan.md) 完成并通过退出验收
> 状态：进行中（2026-07-26，B2.8 已完成；待正式人工准入）
> 执行约束：AI-RENDER-300 未完成前不得开始；本任务默认仅 shadow，不自动开启 hard gate。

## 一、任务目标

建立可校准的 Q3 结构语义质量系统：

- 从冻结 SceneSpec、相机、Semantic 图和 instance 图生成结构化期望摘要；
- 对空间类型、可见门窗、核心家具、位置、构图和严重结构漂移输出 Q3 报告；
- 建立独立 `QualityVlmAdapter`；
- 每次外部判断创建 write-ahead `quality_vlm` attempt；
- 在固定标注集上校准误杀、漏检、置信度、稳定性、时延和成本；
- 形成 `GO | EXTEND | NO_GO` 决策记录。

退出条件：Q3、经评测的专用检测器或人工审核至少一项达到生产准入门槛并形成可执行证据。本任务完成不等于自动开启 hard gate。

## 二、范围

### 2.1 在范围

1. `SemanticExpectationV1` 和 `SemanticQualityReportV1`。
2. 当前机位可见门窗和核心家具目标集合。
3. 独立 Quality VLM 协议、适配器、工厂和能力声明。
4. 质量模型配置与 policy version 冻结。
5. `quality_vlm` write-ahead attempt、幂等、恢复和 usage/cost 留痕。
6. 异步 shadow 执行、严格 JSON schema 和 `UNKNOWN` 保守策略。
7. 双人工标注、仲裁、VLM 校准和 holdout 评估。
8. Q3 准入决策报告。

### 2.2 不在范围

- bbox 局部修复和内部保护 mask 比较；
- 错误码到动作的自动重试矩阵；
- 主候选和修复候选的保护区域比较；
- 自动切换备用生成模型；
- 正式 hard gate 和 selected 前置裁决；
- 用户端或管理端质量页面；
- PBR、Blender、Liblib 或旧 Refiner 回退。

已知供应商边界作为下游约束保留：wan2.7 不支持 seed 和 mask，bbox 不冻结保护区。B2 负责提供 bbox、confidence 和结构漂移证据，不在本任务实现局部修复。

## 三、涉及文件

| 动作 | 路径 | 说明 |
|---|---|---|
| 新建 | `app/domains/rendering/semantic_expectation.py` | 可见门窗、家具、相机和允许变化项 |
| 新建 | `app/domains/rendering/quality_rules/q3_semantic.py` | Q3 报告组装与 policy |
| 新建 | `app/integrations/quality_vlm/base.py` | Quality VLM request/result/error |
| 新建 | `app/integrations/quality_vlm/openai_compatible.py` | 多图视觉判断适配器 |
| 新建 | `app/integrations/quality_vlm/factory.py` | 从冻结模型配置构建适配器 |
| 修改 | `app/domains/rendering/config_freeze.py` | 冻结质量模型和 Q3 policy |
| 修改 | `app/core/config.py`、`app/core/runtime_config.py`、`app/domains/admin/{schemas,router}.py` | 独立质量模型运营配置与冻结来源 |
| 修改 | `app/workers/quality_tasks.py` | B1 完成后串接 Q3 shadow |
| 修改 | `app/db/models.py` | 为现有 `RenderAttempt` 增加 relationship 或 writer 所需映射；`attempt_type=quality_vlm` 及留痕字段已存在，默认不做 schema 变更 |
| 修改 | `scripts/score_eval_vlm.py` | 固定 schema、attempt 数据和校准输出 |
| 修改 | `scripts/eval_lib.py`、`score_eval.py` | Q3 指标、混淆矩阵和置信度校准 |
| 新建 | `eval/schemas/semantic-expectation-v1.json` | Q3 输入 schema |
| 新建 | `eval/schemas/semantic-quality-report-v1.json` | Q3 输出 schema |
| 测试 | `tests/domains/rendering/test_semantic_*`、`tests/integrations/quality_vlm/*` | 期望集合、解析、attempt 和 shadow |

## 四、核心契约

### 4.1 SemanticExpectationV1

至少包含：

- `room_type`；
- `visible_openings[]`：id、kind、expected orientation、normalized bbox；
- `visible_core_furniture[]`：instance id、category、normalized bbox、visible ratio、occlusion ratio；
- `camera`：horizon、主要消失方向、构图安全区；
- `allowed_changes[]`；
- `forbidden_changes[]`；
- SceneSpec、相机、布局、ControlBundle 和 instance map hash。

目标集合只使用当前机位可见对象，不按房间全量对象计算。

### 4.2 SemanticQualityReportV1

至少包含：

- `room_type_match`；
- `visible_opening_recall`；
- `unexpected_opening_count`；
- `opening_position_match`；
- `core_furniture_recall`；
- `furniture_position_match`；
- `camera_composition_match`；
- `wireframe_or_placeholder_detected`；
- `severe_structure_drift`；
- `aesthetic_score`；
- `confidence`；
- `issues[]`；
- `decision=PASS | FAIL | UNKNOWN`。

对象问题应携带 expected id、observed bbox、confidence 和证据索引。

### 4.3 Quality VLM attempt

`RenderAttempt.attempt_type=quality_vlm`，每次真实外部调用一行：

- 复用现有 `RenderAttempt` schema 和字段，不把 `quality_vlm` 描述为新增数据库类型；
- write-ahead commit；
- `input_hash` 覆盖效果图、控制图、期望摘要和 Prompt；
- `renderer_config_hash` 使用冻结质量模型配置；
- `prompt` 保存模板渲染结果或可复算模板版本；
- `usage_json`、`unit_price_snapshot_json`、`duration_ms`、provider request id 完整；
- JSON 解析失败也必须终结 attempt；
- 重复任务先按 input hash 查询，不重复收费调用。

Q3 `report_hash` 只保证同一个已落库 attempt 响应重新解析时稳定。不同 attempt 即使输入、Prompt 和模型名相同，也作为不同随机外部判断保留，依靠 `source_attempt_id`、模型配置 hash、Prompt hash、图片 hash 和供应商响应 provenance 追溯，不承诺跨 attempt hash 相同。

## 五、开发步骤

### Task B2.1：冻结 Q3 输入与输出 schema

状态：已完成（2026-07-26）

- [x] 为 `SemanticExpectationV1` 编写 schema 和 canonical hash 测试。
- [x] 为 `SemanticQualityReportV1` 编写严格解析、枚举、范围和缺字段测试。
- [x] 验证同一 attempt 响应重复解析得到相同报告，跨 attempt 不作确定性 hash 断言。
- [x] 冻结 Q3 issue code、对象定位和 `UNKNOWN` 规则。
- [x] 增加 schema fixture 和版本不兼容测试。

### Task B2.2：构建当前机位结构化期望

状态：已完成（2026-07-26）

- [x] 复用 `perspective.py` 生成可见门窗目标。
- [x] 复用 instance map 生成可见核心家具、bbox、可见比例和遮挡率。
- [x] 建立房间类型到核心家具类别的版本化规则。
- [x] 生成相机 horizon、方位和构图安全区。
- [x] 固定夹具覆盖门窗遮挡、家具重叠、窄空间和横竖画幅。
- [x] 验证同源 hash 和确定性。

### Task B2.3：质量模型配置冻结

状态：已完成（2026-07-26）

- [x] 定义质量模型能力：多图输入、结构化 JSON、最大图片数、最大像素和地域。
- [x] job 创建时冻结质量模型 config id、protocol、model、params、unit price 和 policy version。
- [x] 快照不保存 API key；运行时只从同租户模型实体读取密钥。
- [x] 缺模型、模型删除、能力不匹配时输出稳定 `quality_vlm_config_*`，不影响 selected。
- [x] 配置变化只影响新任务。

### Task B2.4：QualityVlmAdapter

状态：已完成（2026-07-26）

- [x] 先写 request serialization 和 response schema 测试。
- [x] 实现独立 adapter，不复用图片生成 `AiRenderAdapter`。
- [x] 按固定顺序发送效果图、whitebox、semantic、instance 可视化图和文本摘要。
- [x] 严格解析 JSON；自由文本、围栏和字段缺失按明确策略处理。
- [x] 实现超时、限流、5xx、无效响应和 usage 提取。
- [x] 日志只记录 hash、模型、usage、时延和错误码。

### Task B2.5：Write-ahead attempt 与异步 shadow

状态：已完成（2026-07-26）

任务级实施计划: [Task B2.5 Write-ahead attempt 与异步 shadow 实施计划](2026-07-26-task-b2-5-write-ahead-shadow-implementation-plan.md)

- [x] 测试 attempt 在外部调用前已提交。
- [x] 测试成功、失败、超时、解析失败和 worker 崩溃的终态收敛。
- [x] 测试同 input hash 重复投递不重复调用。
- [x] quality task 在 B1 deterministic report 完成后执行 Q3。
- [x] Q3 报告写 `source_attempt_id` 并更新资产 provenance。
- [x] 验证 `source_attempt_id` 使用既有字段并受 `ON DELETE RESTRICT` 保护，无需新增 attempt 类型 migration。
- [x] 验证任何 Q3 结果和异常均不修改 selected、scene/job、配额和通知。

### Task B2.6：人工标注与校准

状态：已完成（2026-07-26，30 输出 pilot 范围）

任务级实施计划: [Task B2.6 Q3 人工标注与校准实施计划](2026-07-26-task-b2-6-q3-annotation-calibration-implementation-plan.md)

- [x] 扩展 B1 固定评测集的 Q3 标签工具：空间类型、逐门窗、逐家具、构图、严重漂移和美观度。
- [x] 本轮 30 输出 shadow pilot 跳过双评分员、仲裁、人工校准与正式 holdout；相关工具保留，正式准入前必须恢复。
- [x] 本轮不迭代 Prompt、模型和置信度阈值；仅记录当前冻结快照与运行指标。
- [x] 本轮不形成正式 holdout 结论，30 输出全部只作 shadow 观测。
- [x] shadow pilot 输出决策/置信度/issue 分布、JSON 有效率、成功率、P95 和成本；不输出人工真值 P/R/F1、误杀或漏检。
- [x] pilot 结果只允许 `EXTEND`，不得作为 `GO` 或 hard gate 依据。
- [x] 每个 case 的重复输出按独立 generation attempt 计数；quality task 重试与同一 attempt 重解析不增加分母。已核验 30 个 selected asset 一一锚定 30 个不同且成功的 generation attempt。

### Task B2.7：准入评审与退出

状态：已完成（2026-07-26，pilot `EXTEND` 决策；整体 B2 仍进行中）

任务级实施计划: [Task B2.7 Q3 准入评审与退出实施计划](2026-07-26-task-b2-7-admission-review-implementation-plan.md)

- [x] 对照上位设计 §17.3 逐项报告分子、分母和单侧 95% 置信区间；不可计算的人工真值指标明确记为不可判定。
- [x] 任一结构指标不达标或不可判定时不得用美观度抵消。
- [x] 形成 [`EXTEND` 准入记录](2026-07-26-ai-render-400-q3-pilot-admission-record.md)。
- [x] 本轮不具备 `GO` 条件；hard gate 保持关闭，未改变用户状态机。
- [x] 执行受影响测试、Ruff、fake smoke 和真实 shadow smoke；数据库 schema 本轮无新增 migration。
- [x] 更新本计划与 MVP 主计划状态。

### Task B2.8：Q3 严格响应稳定化

状态：已完成（2026-07-26）

任务级实施计划: [Task B2.8 Q3 严格响应稳定化实施计划](2026-07-26-task-b2-8-q3-response-invalid-retry-implementation-plan.md)

- [x] 对严格 JSON 无效响应保留脱敏 receipt，便于核对供应商调用与成本。
- [x] 新冻结 Q3 v2 policy 对 `response_invalid` 最多补发一次独立 write-ahead 调用。
- [x] 二次无效稳定收敛为 `UNKNOWN`，不放宽 schema 且不影响交付状态。
- [x] 完成 adapter、worker 与 30 输出 fake shadow 回归；不重复发起有成本的真实跑批。
- [x] 准入结论保持 `EXTEND`，hard gate 继续关闭。

## 六、验证方式

### 6.1 自动化

```sh
cd apps/api
uv run pytest tests/domains/rendering/test_semantic_expectation.py -q
uv run pytest tests/domains/rendering/test_semantic_quality.py -q
uv run pytest tests/integrations/quality_vlm -q
uv run pytest tests/workers/test_quality_tasks.py -q
uv run pytest -q
uv run ruff check app tests scripts
uv run alembic upgrade head
```

### 6.2 真实 shadow

- 使用内部租户和已审核质量模型；
- 至少执行 smoke 集后再执行完整 calibration；
- 证明 selected、状态、配额和通知不变；
- 证明一次外部调用对应一个 `quality_vlm` attempt；
- 证明报告可追溯到效果图、控制图、期望摘要和模型配置；
- 所有原图和响应按安全规范存储，不提交凭证。

## 七、验收门槛

- [ ] Q3 报告字段完整并通过严格 schema。
- [ ] 可见门窗和家具目标使用当前机位集合。
- [ ] 每次 VLM 调用都有 write-ahead attempt。
- [ ] 输入、Prompt、模型、usage、成本和输出可审计。
- [ ] 重复任务不重复调用。
- [ ] VLM 失败只产生 `UNKNOWN`，不影响当前交付。
- [ ] calibration/holdout 严格隔离。
- [ ] 输出误杀、漏检、低置信度和置信区间。
- [ ] Q3、专用检测器或人工审核至少一项达到准入门槛。
- [x] 已形成 [`EXTEND` 报告](2026-07-26-ai-render-400-q3-pilot-admission-record.md)。
- [x] hard gate 保持关闭；本轮未申请开启。

## 八、上下游影响

- **上游**：强依赖 AI-RENDER-300 的报告表、评测集、统计和 quality queue。
- **阶段 C**：消费 Q3 issue code、对象 id、bbox 和 confidence，决定局部修复或全局重试。
- **供应商边界**：阶段 C 只能以 bbox 调用 wan2.7，不能依赖 seed/mask，且必须把保护区域漂移检测作为 hard gate。
- **模型配置**：新增质量模型冻结契约；若进入 API，必须导出 OpenAPI 并重生成 client。
- **数据库**：复用现有 `RenderAttempt` 的 `quality_vlm` 语义和留痕字段；本任务默认不为 attempt 新增 migration。报告引用沿用 B1 的 `ON DELETE RESTRICT`。
- **部署**：quality worker 需要独立并发、超时、限流和成本监控。
- **用户端**：本任务无页面和交互变化。

## 九、风险与回退

- VLM shadow 可独立关闭，已生成报告和 attempt 保留；
- Prompt、模型或阈值变化必须提升 policy version 并重跑固定评测；
- JSON 解析不稳定时输出 UNKNOWN，不写 FAIL；
- 质量模型不可用不阻塞当前渲染交付；
- 校准不达标时结论为 EXTEND/NO_GO，不通过降低门槛强行上线；
- 若 VLM 无法达到门槛，可评估专用检测器或人工审核，但必须另行更新本计划后再实施。
