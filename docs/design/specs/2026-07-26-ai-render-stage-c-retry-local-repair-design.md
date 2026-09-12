# 阶段 C：针对性重试、局部修复与候选裁决设计

状态: 已确认（2026-07-26；按 AI-RENDER-500 逐任务实施）

上位规格：[AI 唯一生产渲染链优化设计](2026-07-24-ai-only-production-rendering-design.md)

前置设计：[阶段 B：AI 渲染质量评测与结构语义裁决设计](2026-07-26-ai-render-stage-b-quality-evaluation-design.md)

对应plans：[AI-RENDER-500 阶段 C plans](../plans/2026-07-26-task-ai-render-500-targeted-retry-local-repair-implementation-plan.md)

## 1. 文档目的

阶段 C 把阶段 B 产生的版本化质量证据转换为受预算、幂等和漂移保护约束的自动动作，形成以下最小闭环：

1. 主模型生成候选图 A。
2. 对 A 执行 Q0-Q3 质量评测。
3. 根据稳定 issue code、目标对象和区域证据生成确定性的恢复决策。
4. 局部问题最多执行一次 bbox 修复，得到候选图 B。
5. 全局结构问题最多执行一次全局重生成，得到候选图 A2。
6. 对候选图执行结构与保护区比较。
7. 选择可交付候选，或以稳定失败码结束；不回退 PBR 链。

本阶段不以“生成更多图片”为目标，而以“只在有证据、有预算、可验证时进行一次针对性恢复”为目标。

## 2. 第一性原则与冻结决定

### 2.1 第一性原则

1. **先有候选，后做裁决。** 在 `execute` 模式下，未经质量闸和候选裁决的图片不得直接标记为 `selected`。
2. **只根据结构化证据行动。** 编排器只消费版本化 issue code、对象 ID、bbox、置信度和报告 hash，不解析自由文本。
3. **局部问题局部修，全局问题全局重生成。** 不用 bbox 修复承担房间类型、相机、墙体或多开口等全局结构问题。
4. **保护区优先。** 供应商 bbox 不提供冻结区保证，修复结果必须经过独立的保护区漂移硬闸。
5. **未知不等于通过。** Q3 不可用、报告损坏或契约不匹配时，不得自动触发付费修复，也不得冒充质量通过。
6. **每次付费调用先留痕。** generation、repair 和 quality VLM 均必须先建立 write-ahead attempt，再调用供应商。
7. **有限恢复。** 单场景最多一次全局重生成、一次局部修复；相同失败码不得用完全相同输入创建新的业务 attempt。同 attempt 内的 rate-limit transport 恢复属于上位规格冻结的例外，不创建新业务 attempt。
8. **不隐藏供应商能力缺口。** `wan2.7-image-pro` 不支持 mask 和 seed；不得在配置或审计中声称已发送。
9. **失败可解释。** 每次动作都必须能追溯到源候选、质量报告、冻结策略、模型配置和预算快照。
10. **不回退旧链。** 阶段 C 失败后直接进入可重试失败态，不回退 PBR、Blender、Liblib 或旧 AI refiner。

### 2.2 本设计冻结的决定

1. 阶段 C 使用 `off`、`plan_only`、`execute` 三种模式，默认 `off`。
2. 阶段 C 工程开发可与 B2 正式人工准入并行，但生产 `execute` 启用受 B2 `GO` 或等价已校准质量裁判阻塞。
3. `plan_only` 只生成并保存恢复决策，不调用修复或备用模型，不改变已选结果。
4. `execute` 使用候选优先流程，最终选择发生在质量评测和必要恢复之后。
5. 局部修复使用一张源图、一个目标对象和一个 bbox；首版不支持多目标批量修复。
6. 实例图仅用于定位、保护区构建和质量比较，不发送给主生成模型。
7. 修复请求只发送 bbox，不发送 mask 和 seed。
8. 保护区漂移检查是 `execute` 的硬闸，不能被 Q3 置信度或供应商成功响应绕过。
9. `RenderScene.retry_count` 继续表示用户手动重试，不复用为自动恢复计数；自动计数从 attempts 和 decisions 计算。
10. 旧 `_maybe_refine()` 不作为阶段 C 基础；`execute` 启用时旧 refiner 必须关闭，旧实现的物理删除留给阶段 D。
11. 资产 variant 收敛为 `ai_primary`、`ai_repaired`、`preview`；旧 `ai_enhanced` 在阶段 C 数据迁移中清理。
12. attempt type 收敛为 `generation`、`repair`、`quality_vlm`；旧 `refine` writer 在阶段 C 停用，物理清理留给阶段 D。
13. 质量报告新增 `edit_comparison` 类型，用于保存 A/B 比较和候选裁决证据。
14. 自动备用模型必须通过独立能力验证和评测准入；未配置合格备用模型时，`USE_BACKUP_MODEL` 必须确定性失败，不得隐式换模。
15. provider 限流恢复属于同一 attempt 内的 transport 行为，不进入恢复规划器动作枚举；其指数退避与 jitter 只受供应商调用 deadline 约束。
16. `EDIT_UNCERTAIN` 在 A 已独立通过可交付硬闸时默认选择 A；A 自身未通过硬闸时，不得用“比较不确定”绕过质量门槛，应进入剩余的全局重试或失败分支。

## 3. 当前基础与缺口

### 3.1 可直接复用的基础

- 阶段 A 已冻结 SceneSpec、相机、白模图、Semantic 图、实例图和 `ControlBundle`。
- `instance_map.py` 已提供稳定家具对象 ID、像素 bbox、可见像素数、理想像素数和遮挡比例。
- `wan2.7-image-pro` 已验证支持多图输入、中文 Prompt 和 bbox 编辑。
- `ProtocolCapabilities` 已暴露 `supports_edit`、`supports_bbox_edit`、`supports_mask_edit`、`supports_seed` 等能力。
- `AiRenderRequest.extra_edit_parameters` 已可透传供应商编辑参数，但目前仍是无约束字典。
- `RenderAttempt` 已支持 write-ahead、`input_hash`、模型配置快照、用量、价格和耗时留痕。
- `RenderAsset` 已支持 candidate、selected、rejected 状态和 provenance。
- 阶段 B1 已实现 Q0-Q2 确定性报告、稳定 issue code 和 insert-only 审计表。
- 阶段 B2 的 Q3 结构语义代码位于当前开发 worktree，[30 输出 pilot](../plans/2026-07-26-ai-render-400-q3-pilot-admission-record.md) 结论仍为 `EXTEND`：严格 JSON 有效率 20/30（66.67%，单侧 95% 下界 51.66%），不足以支持生产 hard gate；阶段 C 只能把它视为待准入依赖，不能视为已稳定交付物。
- pipeline 已有 scene claim、心跳、fencing、异常回滚和 outbox 基础。

### 3.2 必须补齐的缺口

1. 当前主 pipeline 在质量评测前即把生成图标记为 `selected`。
2. 当前异步质量 worker 只评估 selected 资产，无法参与候选裁决。
3. 当前 `_maybe_refine()` 是无结构化问题定位的旧式全图精修，不能满足阶段 C。
4. bbox 参数为自由字典，缺少版本化 schema、坐标转换、padding 和 hash 规则。
5. 缺少质量 issue 到恢复动作的确定性矩阵。
6. 缺少 A/B 保护区漂移报告和候选选择规则。
7. 缺少自动恢复预算、调用次数和 deadline 的统一冻结。
8. 缺少不调用供应商的 `plan_only` 观测入口。
9. 缺少恢复决策的 insert-only 审计记录。
10. 缺少备用模型的独立能力准入与确定性切换规则。

### 3.3 供应商已知硬边界

阶段 C 必须把 AI-RENDER-100 spike 的下列结论视为输入契约，而不是待实现能力：

| 能力 | `wan2.7-image-pro` 结论 | 阶段 C 约束 |
|---|---|---|
| 多图输入 | 支持，最多 9 张 | 主生成继续使用冻结的双控制图 |
| 中文 Prompt | 支持 | Prompt 使用版本化中文模板 |
| bbox 编辑 | 支持 | 采用供应商三层 `bbox_list` 结构 |
| mask 编辑 | 不支持 | mask 只用于内部比较，不发送 |
| seed | 静默忽略 | 请求和 provenance 均不得声称 seed 生效 |
| bbox 外保护 | 不保证 | 保护区漂移是修复结果硬闸 |
| 输出 | 2048 级输出已验证 | 实际宽高、重采样和裁剪规则必须冻结 |

## 4. 范围

### 4.1 本阶段范围

- 恢复模式、策略快照、决策契约和审计表。
- issue code 到动作的确定性决策矩阵。
- 候选资产生命周期和候选质量评测。
- 单对象 bbox 局部修复。
- 一次全局重生成和可选备用模型切换。
- A/B 结构与保护区比较。
- 成本、调用次数、deadline 和幂等恢复。
- 最终候选裁决、provenance 和稳定失败语义。
- `off`、`plan_only`、`execute` 的配置、监控和逐级准入。

### 4.2 不在本阶段范围

- 恢复已删除的 PBR/Blender 在线运行时；阶段 C 不新增任何相关入口。
- 物理删除仍处于 factory 接线状态的 Liblib 现役协议和旧 refiner；该清理属于阶段 D。
- 训练自有生成模型、检测模型或分割模型。
- 多对象、多 bbox 或多轮局部编辑。
- mask 编辑、inpainting 专用接口或 seed 控制。
- 在 B2 未准入前启用生产质量硬闸。
- 将自由文本解释作为自动动作依据。
- 修改用户额度扣减口径；自动恢复成本由平台预算承担，具体商业计费另行设计。

## 5. 运行模式与总体架构

### 5.1 三种运行模式

| 模式 | 候选质量评测 | 生成恢复决策 | 额外付费调用 | 改变 selected | 用途 |
|---|---:|---:|---:|---:|---|
| `off` | 保持阶段 B 行为 | 否 | 否 | 保持现状 | 默认与紧急关闭 |
| `plan_only` | 异步评测 | 是 | 否 | 否 | 观察动作分布、成本预测和误触发 |
| `execute` | 同步候选闸 | 是 | 受预算限制 | 是 | 准入后的生产闭环 |

模式必须冻结到 render job 的 renderer config snapshot。运行中修改管理端配置不得改变已创建 job 的行为。

`off/plan_only` 下，Q0/Q1 的“固定执行”和 Q2/Q3 的 `enforce` 只影响报告与恢复
规划输入，不会撤回已 selected 资产；它们不是用户交付闸。只有 `execute` 使用
同步 candidate-first 流程，才会在 selected 之前应用对应 `enforce` 裁决。

### 5.2 总体流程

```mermaid
flowchart TD
  S["冻结 SceneSpec、ControlBundle 与恢复策略"] --> A["generation attempt：生成候选 A"]
  A --> QA["Q0-Q3 评测候选 A"]
  QA --> D["RecoveryDecisionV1"]
  D -->|ACCEPT_PRIMARY| F["选择 A"]
  D -->|LOCAL_BBOX_REPAIR| B["repair attempt：生成候选 B"]
  B --> C["EditComparisonReportV1"]
  C -->|B 通过| FB["选择 B"]
  C -->|B 漂移，A 可交付| F
  C -->|均不可交付且仍有预算| R["generation attempt：全局重生成 A2"]
  D -->|GLOBAL_REGENERATE| R
  D -->|USE_BACKUP_MODEL| R
  R --> QR["评测 A2 并进行最终裁决"]
  QR -->|通过| FR["选择 A2"]
  QR -->|失败| X["场景失败，不回退旧链"]
  D -->|FAIL 或 DEFER| X
  F --> P["写入 selected 与完整 provenance"]
  FB --> P
  FR --> P
```

### 5.3 `plan_only` 特殊流程

`plan_only` 不改变现有用户链路：

1. 生成图仍按当前流程 selected。
2. 阶段 B 异步质量任务完成报告。
3. 恢复规划器读取报告并写入 `RecoveryDecisionV1`。
4. 记录若执行该动作所需的模型、预计成本、调用次数和目标 bbox。
5. 不创建 generation/repair attempt，不调用供应商，不改变资产状态。
6. 异步报告即使为 `FAIL` 也不撤回 selected；该结论仅供运营观测和后续策略校准。

### 5.4 `execute` 启用条件

同时满足以下条件才允许进入 `execute`：

1. B2 正式准入结论为 `GO`，或已替换为另一套通过同等评测的结构质量裁判。
2. 阶段 C 固定评测集达到第 16 节门槛。
3. 主模型与修复模型配置冻结并具备价格快照。
4. 保护区漂移硬闸已启用，不能配置为跳过。
5. 旧 refiner 已关闭。
6. 配置发布通过双人复核，并保留一键切回 `plan_only` 和 `off` 的能力。

## 6. 版本化契约

### 6.1 `RecoveryPolicyV1`

恢复策略必须作为 renderer config snapshot 的一部分冻结：

```json
{
  "schema_version": "recovery-policy-v1",
  "mode": "off",
  "policy_version": "recovery-v1",
  "max_generation_attempts": 2,
  "max_repair_attempts": 1,
  "max_total_cost_fen": 0,
  "deadline_seconds": 0,
  "repair_region_policy_version": "repair-region-v1",
  "edit_comparison_policy_version": "edit-comparison-v1",
  "quality_admission_decision": "EXTEND",
  "quality_admission_record_hash": "",
  "quality_policy_hash": "",
  "primary_model_config_hash": "",
  "repair_model_config_hash": "",
  "backup_model_config_hash": null,
  "q3_required": false
}
```

约束：

- `max_generation_attempts` 最大为 2，包含初次生成。
- `max_repair_attempts` 最大为 1。
- `max_total_cost_fen` 和 `deadline_seconds` 必须为正数才能启用 `execute`。
- `q3_required` 由同一 renderer snapshot 中的 Q3 门禁模式派生：
  `enforce=true`，`off/shadow=false`；不得在恢复策略中独立修改。
- `quality_admission_decision` 只允许 `UNSET`、`GO`、`EXTEND`、`NO_GO`；当前冻结值为 `EXTEND`。
- 仅当 Q3 为 `enforce` 时，`execute` 要求 admission decision 为 `GO`，且 admission record hash、Q3 policy hash 和质量模型配置 hash 与获批证据完全一致。
- admission 变更必须经过管理端重要操作审计；不得只靠环境变量或单个布尔值绕过。
- 配置 hash 只引用已冻结模型配置，不读取运行时可变配置。
- provider rate limit 的指数退避、jitter 和恢复调用由供应商适配器在同一 attempt 内执行，只使用冻结模型配置中的 timeout 和场景总 deadline；`RecoveryPolicyV1` 不另设 provider retry 次数。

### 6.2 `RepairRegionV1`

局部区域使用与供应商无关的规范化契约：

```json
{
  "schema_version": "repair-region-v1",
  "target_object_id": "furniture-slot-id",
  "source": "instance_expected",
  "coordinate_space": "source_candidate_normalized_v1",
  "source_asset_content_hash": "sha256",
  "normalized_bbox": [0.1, 0.2, 0.4, 0.6],
  "pixel_bbox": [205, 410, 819, 1229],
  "source_width": 2048,
  "source_height": 2048,
  "padding_policy_version": "repair-padding-v1",
  "region_hash": "sha256"
}
```

冻结规则：

1. canonical bbox 使用 `[x1, y1, x2, y2]`，左上闭、右下开。
2. `normalized_bbox` 明确锚定源候选图片经过 EXIF 方向归一化后的实际解码画布，不锚定逻辑画布、控制图画布或供应商请求画布。
3. `source_width`、`source_height` 必须等于源候选的实际解码尺寸，`source_asset_content_hash` 把区域绑定到不可替换的源图。
4. 实例图 expected bbox 先按阶段 A 冻结的逻辑画布到输出画布变换转换为规范化坐标，再映射到源候选实际像素；变换和取整规则纳入 `padding_policy_version`。
5. 规范化坐标范围为 `[0, 1]`，并满足 `x1 < x2`、`y1 < y2`。
6. bbox 优先来自实例图中的 expected object bbox。
7. 若 Q3 返回同一对象的 observed bbox，可按策略取 expected 与 observed 的并集；不得仅依赖 VLM 自由定位。
8. padding 由版本化策略计算，先在源候选规范化空间扩张，再 clamp，最后使用冻结的取整规则转像素坐标。
9. 过小、过大、跨越保护开口或无法绑定单一对象的区域不得进入局部修复，应升级为全局重生成或失败。
10. 首版只允许一个对象、一个区域和一张源候选图。
11. `region_hash` 覆盖 coordinate space、源资产 content hash、源宽高、规范化 bbox、像素 bbox 和 padding policy，禁止同一数值 bbox 在不同画布间复用。

供应商适配器负责把 `RepairRegionV1.pixel_bbox` 转为已验证的单图三层结构：

```json
{
  "bbox_list": [
    [
      [205, 410, 819, 1229]
    ]
  ]
}
```

禁止业务层直接构造 `extra_edit_parameters` 自由字典。

### 6.3 `RecoveryDecisionV1`

恢复规划器的输出必须可复算：

```json
{
  "schema_version": "recovery-decision-v1",
  "policy_version": "recovery-v1",
  "mode": "plan_only",
  "action": "LOCAL_BBOX_REPAIR",
  "scope": "local",
  "source_asset_content_hash": "sha256",
  "source_report_hashes": ["sha256"],
  "issue_codes": ["quality_structure_furniture_missing"],
  "target_object_ids": ["furniture-slot-id"],
  "repair_region": {},
  "generation_attempts_used": 1,
  "repair_attempts_used": 0,
  "projected_cost_fen": 0,
  "budget_remaining_fen": 0,
  "reason_code": "eligible_single_object_local_issue",
  "decision_hash": "sha256"
}
```

动作枚举冻结为：

- `ACCEPT_PRIMARY`
- `LOCAL_BBOX_REPAIR`
- `GLOBAL_REGENERATE`
- `USE_BACKUP_MODEL`
- `FAIL`
- `DEFER`

`decision_hash` 覆盖除数据库 ID、时间戳和自身外的 canonical 文档，明确包含 `mode`。因此同一资产和报告在 `plan_only` 与 `execute` 下产生不同 decision hash 和不同幂等行；数据库唯一键中的 `mode` 同时提供可查询约束。canonical JSON 使用 UTF-8、键排序、无多余空白、整数保持整数、浮点按 schema 规定精度规范化。

### 6.4 `EditComparisonReportV1`

候选 B 生成后必须保存比较报告：

```json
{
  "schema_version": "edit-comparison-report-v1",
  "policy_version": "edit-comparison-v1",
  "source_asset_content_hash": "sha256",
  "candidate_asset_content_hash": "sha256",
  "repair_region_hash": "sha256",
  "dimension_match": true,
  "crop_and_fov_match": true,
  "target_region_improvement": "pass",
  "protected_region_pixel_drift": 0.0,
  "protected_region_edge_drift": 0.0,
  "opening_structure_result": "pass",
  "q3_candidate_result": "pass",
  "decision": "EDIT_ACCEPTED",
  "issue_codes": [],
  "report_hash": "sha256"
}
```

裁决枚举冻结为：

- `EDIT_ACCEPTED`
- `EDIT_REJECTED_DRIFT`
- `EDIT_REJECTED_QUALITY`
- `EDIT_UNCERTAIN`

阈值不得硬编码在比较器中，必须来自 `edit_comparison_policy_version` 对应的冻结配置。

## 7. 数据模型与保留策略

### 7.1 新增 `render_recovery_decisions`

建议新增 insert-only 审计表：

| 字段 | 说明 |
|---|---|
| `id` | UUID 主键 |
| `tenant_id` | 租户隔离 |
| `render_scene_id` | 场景外键，`ON DELETE RESTRICT` |
| `source_asset_id` | 源候选外键，`ON DELETE RESTRICT` |
| `source_quality_report_hashes_json` | 排序后的报告 hash，作为不可变决策输入留痕 |
| `schema_version` | `recovery-decision-v1` |
| `policy_version` | 冻结策略版本 |
| `mode` | `plan_only` 或 `execute` |
| `action` | 决策动作 |
| `scope` | `none`、`local`、`global`、`provider` |
| `issue_codes_json` | 排序去重后的稳定 issue code |
| `target_object_ids_json` | 排序后的对象 ID |
| `repair_region_json` | 可空的 `RepairRegionV1` |
| `input_hash` | 源资产、报告、策略和预算状态 hash |
| `decision_json` | 完整 canonical 决策文档 |
| `decision_hash` | canonical SHA-256 |
| `created_at` | 创建时间 |

幂等约束：

```text
(render_scene_id, source_asset_id, policy_version, mode, input_hash)
```

报告与决策是审计证据。删除 scene、asset 或 report 不得级联删除恢复决策；有引用时应拒绝删除或采用单独归档流程。

为报告引用增加关联表 `render_recovery_decision_reports`：

| 字段 | 说明 |
|---|---|
| `decision_id` | 指向 `render_recovery_decisions.id`，`ON DELETE RESTRICT` |
| `quality_report_id` | 指向 `render_quality_reports.id`，`ON DELETE RESTRICT` |
| `created_at` | 创建时间 |

`(decision_id, quality_report_id)` 为联合主键。不得只在 JSON 中保存 report ID；关联表负责数据库引用完整性，decision JSON 中的 report hash 负责长期事实对账。

### 7.2 扩展质量报告类型

`render_quality_reports.report_type` 增加：

```text
edit_comparison
```

`edit_comparison` 报告：

- `render_asset_id` 指向修复候选 B。
- `source_attempt_id` 指向 repair attempt。
- `report_json` 使用 `EditComparisonReportV1`。
- `quality_config_hash` 指向比较策略快照。
- `report_hash` 仍遵循阶段 B 的 canonical 规则。

### 7.3 资产 variant 和状态

| variant | 用途 | 初始状态 |
|---|---|---|
| `ai_primary` | 初次生成、全局重生成或备用模型生成的候选 | `candidate` |
| `ai_repaired` | bbox 修复候选 | `candidate` |
| `preview` | 非生产预览 | 保持现有语义 |

最终裁决事务：

1. 一个候选改为 `selected`。
2. 同场景其他未选候选改为 `rejected`。
3. scene 改为完成态并引用最终资产。
4. 写入最终 provenance 和质量 outbox。
5. 以上操作必须受 scene claim token fencing 保护。

### 7.4 attempt type

| attempt type | 语义 |
|---|---|
| `generation` | 初次生成、一次全局重生成或备用模型生成 |
| `repair` | 一次 bbox 局部修复 |
| `quality_vlm` | Q3 结构语义评测 |

供应商网络重试不得创建新的业务 attempt；attempt 内部 transport retry 次数写入 usage 或 response metadata。只有业务输入、模型或动作发生变化时才创建新 attempt。

## 8. 恢复决策矩阵

### 8.1 决策优先级

同一候选存在多个问题时按以下优先级裁决：

1. 输入、契约或能力错误。
2. 供应商、存储或下载错误。
3. 全局结构问题。
4. 多对象或无法定位的局部问题。
5. 单对象局部问题。
6. 仅建议性问题。
7. 无问题。

高优先级动作覆盖低优先级动作，禁止同时执行局部修复和全局重生成。

### 8.2 问题到动作

| 问题组 | 典型 issue | 首选动作 | 预算耗尽 |
|---|---|---|---|
| 输入/契约 | input snapshot、camera、ControlBundle、hash 不一致 | `FAIL` | `FAIL` |
| 能力 | 不支持 bbox、多图或配置不匹配 | `FAIL` | `FAIL` |
| provider 限流 | `provider_rate_limited` | 同 attempt 内指数退避 + jitter（非 planner action） | deadline 后保留原错误码，合格备用模型或 `FAIL` |
| provider 瞬时超时 | `provider_timeout` | 同 attempt resume；不可恢复时 `GLOBAL_REGENERATE` 或合格备用模型 | `FAIL` |
| provider 永久错误 | 鉴权、参数、内容策略 | `FAIL` | `FAIL` |
| 空白/损坏输出 | blank、corrupt、download invalid | `GLOBAL_REGENERATE` | 备用模型或 `FAIL` |
| 全局线框泄漏 | 多区域 wireframe/placeholder | `GLOBAL_REGENERATE` | `FAIL` |
| 局部线框泄漏 | 单一对象附近且可定位 | `LOCAL_BBOX_REPAIR` | A 可交付则 A，否则 `FAIL` |
| 房间类型错误 | room type mismatch | `GLOBAL_REGENERATE` | `FAIL` |
| 相机/透视漂移 | camera/perspective drift | `GLOBAL_REGENERATE` | `FAIL` |
| 墙体/开口错误 | missing/unexpected opening、position drift | `GLOBAL_REGENERATE` | `FAIL` |
| 单家具缺失/局部异常 | 单 expected object 且 bbox 可靠 | `LOCAL_BBOX_REPAIR` | A 可交付则 A，否则 `FAIL` |
| 多家具缺失 | 多对象或 bbox 交叠 | `GLOBAL_REGENERATE` | `FAIL` |
| Q3 未知/不可用 | timeout、invalid、unsupported schema | `DEFER` | `FAIL` 或保持 shadow |
| 无阻断问题 | 全部硬闸通过 | `ACCEPT_PRIMARY` | `ACCEPT_PRIMARY` |

### 8.3 Q3 未知语义

- Q3 门禁为 `off`：不执行 Q3，不产生供应商调用；Q3 不参与恢复裁决。
- Q3 门禁为 `shadow`：报告仅留证据，不参与恢复裁决。
- `plan_only`：保存 `DEFER`，不调用任何恢复模型。
- `execute`：如果冻结策略要求 Q3，当前场景不得选择或修复。供应商或协议异常沿用实际的 `quality_vlm_timeout`、`quality_vlm_rate_limited`、`quality_vlm_provider_error`、`quality_vlm_response_invalid` 等既有错误码；合法报告因 `insufficient_evidence` 或 `low_confidence` 为 UNKNOWN 时，使用 `system_candidate_selection_uncertain`。
- 不得把 timeout、invalid response、低置信度或 schema 不兼容转换为通过。

## 9. 局部修复

### 9.1 进入条件

只有同时满足以下条件才可生成 `LOCAL_BBOX_REPAIR`：

1. 问题属于允许的单对象局部 issue 集。
2. issue 可绑定一个 expected object ID。
3. 实例图存在该对象的有效 bbox。
4. bbox 未越界、未过小、未超过策略允许面积。
5. bbox 与受保护墙体、主要开口或相机关键轮廓不存在不可接受交叠。
6. repair attempt 尚未使用。
7. 预计成本和 deadline 均未超预算。
8. repair 模型配置与能力已冻结。

任一条件不满足时，规划器只能选择全局重生成、失败或 defer。

### 9.2 修复输入

修复请求包含：

- 源候选 A。
- `RepairRegionV1.pixel_bbox`。
- 版本化局部修复 Prompt。
- 目标对象的语义名称、期望位置和允许变化。
- “保持 bbox 外墙体、门窗、相机、家具和材质不变”的明确约束。
- 冻结模型配置和输出尺寸。

不包含：

- mask。
- seed。
- 实例 ID 彩色图。
- 未经 schema 验证的自由参数。

### 9.3 Prompt 约束

修复 Prompt 必须：

1. 只描述一个目标对象和一个局部问题。
2. 使用稳定字段拼装，不直接拼接 VLM 自由文本。
3. 明确要求保持房间类型、视角、墙体、门窗、其他家具和 bbox 外像素内容。
4. 固定模板版本并写入 attempt provenance。
5. 经过内容长度、字符集和敏感字段校验。

## 10. 保护区与候选比较

### 10.1 保护区定义

保护区由源图尺寸、修复 bbox 和冻结边界带共同确定：

```text
protected_region = full_frame - padded_repair_region - uncertain_boundary_band
```

开口、墙体主要轮廓和相机边界即使落在 bbox 附近，也应作为独立结构保护项比较。

### 10.2 比较层级

#### L0：文件与画布

- 文件可解码。
- 宽高、方向和色彩模式符合契约。
- 无额外裁剪、黑边和透明异常。

#### L1：确定性像素与边缘

- 保护区像素变化比例。
- 保护区亮度/颜色差异。
- 保护区边缘漂移。
- 主要开口与墙体轮廓漂移。
- 画幅、裁剪和 FOV 代理指标。

首版优先复用现有 Pillow/NumPy 能力，不为单一指标引入重型模型依赖。新增指标必须版本化并通过 golden fixture。

#### L2：目标区域改善

- 原 issue 是否消失。
- 目标 expected object 是否仍存在且位置合理。
- 是否新增线框、遮挡或明显伪影。

#### L3：结构语义复评

- 对候选 B 重新执行 Q3。
- 比较 A 与 B 的结构 issue 集。
- B 不得引入更高严重度的全局 issue。

### 10.2.1 `EditComparisonMetricsV1`

C4 开工前按以下口径冻结指标 schema；实现不得自行更换坐标、预处理或目标改善定义：

1. A/B 均先执行 EXIF 方向归一化并解码为 RGB；宽高不一致直接由 L0 拒绝，不做隐式 resize、crop、几何配准或色彩匹配。
2. `protected_region_pixel_drift` 定义为保护区内最大 RGB 通道绝对差超过冻结像素差阈值的像素比例；像素差阈值和比例阈值分别进入比较策略。
3. `protected_region_edge_drift` 使用冻结灰度公式和固定有限差分边缘算子生成二值边缘图，计算保护区内 A/B 边缘 XOR 相对 union 的比例；边缘阈值、空 union 语义和边界处理必须写入 schema。
4. `opening_structure_result` 使用阶段 A 同源相机投影得到的 expected opening contour band，对比 A/B 在相同源候选画布上的边缘支持率和轮廓漂移；不允许让 Q3 自由生成新的开口坐标替代 expected contour。
5. `crop_and_fov_match` 是代理指标而非相机参数反解：要求宽高一致、外圈冻结 border band 的边缘漂移不过阈值、主要墙体/开口 contour band 不发生整体位移。报告字段和文档必须保留“proxy”语义。
6. `target_region_improvement` 由触发修复的同一版本检测器在 B 上复跑：Q2 局部问题使用原确定性规则，Q3 家具问题使用同一冻结 Q3 policy。原 issue 消失且未新增同级或更高严重度 issue 才为 `pass`；检测器 UNKNOWN 时为 `unknown`。
7. 所有原始计数、分母、阈值和派生比例都写入报告 metrics，不只保存最终布尔值。
8. 公式、预处理或阈值任一变化都必须提升 metrics/policy version、重生成 golden fixture，并重新跑 calibration/holdout。

### 10.3 裁决规则

1. 任一 L0 失败：`EDIT_REJECTED_QUALITY`。
2. 保护区或开口结构超过阈值：`EDIT_REJECTED_DRIFT`。
3. 目标问题未改善或引入同级/更严重问题：`EDIT_REJECTED_QUALITY`。
4. Q3 不可用或结果不足以裁决：`EDIT_UNCERTAIN`。
5. 所有硬闸通过：`EDIT_ACCEPTED`。

### 10.4 B 被拒绝后的行为

- `EDIT_UNCERTAIN` 且 A 已独立通过可交付硬闸：默认选择 A；不因比较证据不足继续消耗预算。
- `EDIT_UNCERTAIN` 但 A 自身未通过硬闸：不得选择 A；仍有全局重生成预算则生成 A2，否则场景失败。失败依据是 A 的原始硬闸问题，不是 comparison uncertain 本身。
- `EDIT_REJECTED_DRIFT` 或 `EDIT_REJECTED_QUALITY`，且 A 已通过可交付硬闸：拒绝 B，选择 A。
- `EDIT_REJECTED_DRIFT` 或 `EDIT_REJECTED_QUALITY`，A 未通过可交付硬闸且仍有全局重生成预算：拒绝 B，生成 A2。
- `EDIT_REJECTED_DRIFT` 或 `EDIT_REJECTED_QUALITY`，A 未通过且预算耗尽：场景失败。
- 不得因为 B 调用成功就选择 B。
- 不得在 B 漂移后继续进行第二次局部修复。

## 11. 全局重生成与备用模型

### 11.1 全局重生成

全局重生成必须与初次 generation 的输入 hash 不同，差异来源只能是：

- 版本化 Prompt delta。
- 版本化控制表达调整。
- 经准入的备用模型配置。

禁止通过不存在的 seed 变化制造伪差异。

全局重生成最多一次。A2 仍需完整 Q0-Q3 评测，不因“最后一次机会”降低门槛。

### 11.2 备用模型

备用模型只有满足以下条件才能进入冻结配置：

1. 支持本动作所需的多图或 bbox 能力。
2. 通过与主模型相同输入契约的真实请求 spike。
3. 通过固定评测集准入。
4. 有独立 endpoint、模型名、价格、超时和能力快照。
5. provenance 能明确区分主模型与备用模型。

未配置备用模型时，规划器不得输出不可执行的 `USE_BACKUP_MODEL`；应直接选择下一合法动作或失败。

## 12. 候选裁决与最终 provenance

### 12.1 候选选择顺序

在所有候选均完成报告后，按以下规则选择：

1. 只考虑所有硬闸通过的候选。
2. 优先无全局结构 issue 的候选。
3. 对 A/B 比较中，B 只有 `EDIT_ACCEPTED` 才能优先于 A。
4. 对 A/A2 比较，优先阻断 issue 更少、严重度更低的候选。
5. 质量相同时优先调用成本更低、生成次数更少的候选。
6. 仍无法确定时不随机选择，返回 `system_candidate_selection_uncertain`。

### 12.2 最终 provenance

selected 资产至少记录：

- SceneSpec、layout、camera、ControlBundle 和 renderer config hash。
- 主模型、修复模型、备用模型配置 hash。
- generation、repair、quality_vlm attempt IDs。
- 候选资产 ID、content hash 和 variant。
- Q0-Q3 报告 ID 与 report hash。
- recovery decision ID 与 decision hash。
- edit comparison report ID 与 hash。
- 实际动作序列、调用次数、总成本和总耗时。
- 最终选择 reason code。
- 未发送 mask/seed 的能力事实。

## 13. 事务、幂等与恢复

### 13.1 付费调用 write-ahead

每个 generation、repair 和 quality VLM 调用都遵循：

1. 在独立事务中创建或取得幂等 attempt。
2. 提交 attempt 后再调用供应商。
3. 收到 provider request ID 后立即提交 receipt。
4. 下载并校验资产。
5. 在独立事务中登记 candidate 和 attempt 结果。
6. 失败时先 rollback，再写失败状态。

### 13.2 输入 hash

- generation：SceneSpec + ControlBundle 实发子集 + Prompt 模板 + 模型配置 + 动作 delta。
- repair：源资产 content hash + `RepairRegionV1` hash + repair Prompt + 模型配置。
- quality VLM：候选资产 content hash + expectation hash + quality 模型配置。
- decision：源资产 + 报告 hash 集 +策略 + 当前预算状态。
- edit comparison：A/B content hash + region hash +比较策略。

相同输入 hash 不得产生第二次付费调用。

### 13.3 崩溃恢复

| 状态 | 恢复策略 |
|---|---|
| attempt 已创建、无 provider request ID | 依据供应商幂等能力恢复；无法证明未调用时 fail-closed |
| 已有 provider request ID、无资产 | 查询或继续下载；不得直接重发 |
| candidate 已落库、报告缺失 | 重跑可复算质量评测 |
| decision 已落库、动作未执行 | 校验 claim、预算和 mode 后按同一 decision 恢复 |
| repair candidate 已落库、比较缺失 | 重跑比较，不重发 repair |
| selected 事务未完成 | 使用 claim token 重新执行确定性裁决 |

### 13.4 fencing

所有改变 scene、candidate、attempt 或 selected 的写操作都必须校验 claim token。失去 lease 的 worker 可以完成只读计算，但不得提交新的动作或最终选择。

### 13.5 最终裁决原子性

当前 pipeline 的 scene 终态释放与成功资产/outbox 提交存在两事务窗口。阶段 C `execute` 不得沿用该窗口：选择 selected、拒绝其他候选、更新 scene/job 聚合所需状态、写最终 provenance 和创建 outbox 必须在同一受 fencing 保护的数据库事务中完成。

若受现有数据库边界限制无法合并，C8 必须先引入持久化 commit intent，并用故障注入证明每个中间态可确定性重入且不会出现“scene 完成但无 selected”“selected 已写但 scene 仍运行”或重复通知；在完成上述证明前不得把 C8 标记为完成。

## 14. 成本、次数与 deadline

### 14.1 硬上限

单场景自动链：

- generation：最多 2 次，包含初次生成。
- repair：最多 1 次。
- quality VLM：每个被裁决候选最多 1 个成功业务 attempt；协议级 invalid retry 仍遵循 B2 已冻结规则。
- provider rate limit 恢复：同 attempt 内指数退避 + jitter，不占 generation/repair 次数，只受冻结 timeout 和场景总 deadline 限制。
- provider timeout：支持 resume 时在同 attempt 恢复；不可恢复时才进入一次全局重生成或已评测备用模型分支。

### 14.2 预算检查

每次额外付费动作前必须计算：

```text
projected_total = committed_cost + current_attempt_max_cost
```

当价格快照缺失、最大成本无法确定或 projected total 超限时，不调用供应商，写入 `budget_exhausted` 决策。

`plan_only` 保存预计成本，但不占用或扣减预算。

### 14.3 deadline

deadline 从场景自动链开始时间计算，不因重试重置。动作开始前若剩余时间不足该模型的冻结超时预算，则不发起调用。

自动恢复不额外消耗用户“重新渲染”次数；用户手动重试仍创建新 attempt 链并遵循现有额度规则。

### 14.4 重试窗口与配额冲正

阶段 C 不改变现有配额扣减和冲正语义：

1. 重试窗口从首次 generation attempt 建立时打开。
2. 同 attempt provider 恢复、候选质量评测、最多一次 repair、最多一次全局重生成以及最终候选比较均属于同一重试窗口。
3. 只有所有允许动作均已完成或确定性跳过、无进行中或可恢复 attempt、无待恢复 provider receipt，并已形成最终选择或终态失败时，窗口才关闭。
4. 只要存在任何可交付 selected 资产，不得冲正。
5. 只有窗口关闭、job 为终态失败、没有可交付 selected，且 failure origin 符合现有系统/供应商责任规则时，才允许执行一次幂等冲正。
6. 自动恢复不额外扣减用户额度；用户手动重试继续复用现有任务、额度和新 attempt 语义。

C8 必须对“窗口未关闭”“仍有 candidate 但无 selected”“repair 或 A2 仍可恢复”“最终失败且无可交付资产”分别增加冲正测试。

## 15. 错误码与可观测性

### 15.1 新增稳定错误组

建议新增：

```text
system_recovery_policy_invalid
system_recovery_decision_invalid
capability_recovery_action_unsupported
quality_edit_region_invalid
quality_edit_region_unsafe
system_recovery_budget_exhausted
provider_repair_failed
quality_edit_rejected_drift
quality_edit_rejected_quality
quality_edit_comparison_uncertain
system_candidate_selection_uncertain
capability_backup_model_unavailable
system_automatic_recovery_exhausted
```

Q3 运行失败继续复用阶段 B2 已落地的 `quality_vlm_timeout`、`quality_vlm_rate_limited`、`quality_vlm_provider_error`、`quality_vlm_response_invalid`、`quality_vlm_response_too_large` 和 `quality_vlm_interrupted`，阶段 C 不再新增同义的 generic unavailable code。

错误码属于契约；文案可以变化，自动决策不得依赖文案。

### 15.2 结构化事件

至少记录：

- `render.recovery.decision_created`
- `render.recovery.action_started`
- `render.recovery.action_skipped`
- `render.repair.region_built`
- `render.repair.completed`
- `render.edit_comparison.completed`
- `render.candidate.selected`
- `render.candidate.rejected`
- `render.recovery.exhausted`

公共字段包括 tenant、job、scene、attempt、asset、decision、trace、mode、policy、issue code、成本和耗时。

### 15.3 指标

- 各模式场景数。
- action 分布和 issue 到 action 混淆矩阵。
- plan_only 预计调用率与预计成本。
- repair 接受率、漂移拒绝率、质量拒绝率和 uncertain 率。
- 全局重生成成功率。
- 备用模型触发率和成功率。
- 最终无候选率。
- 单场景 generation/repair/quality 调用数。
- 自动恢复增量成本和增量 P95。
- claim 丢失、幂等命中和崩溃恢复次数。

## 16. 评测与准入

### 16.1 数据集

阶段 C 在阶段 B 已冻结的 `apps/../development/api-integration/eval/manifests/`、`schemas/`、`annotations/` 和 scoring 工具上扩展独立恢复评测集，不另建一套不兼容的方法学。继续遵循：

- 使用脱敏 manifest、schema、资产 hash 和 git-ignore run 目录。
- 同一户型族不得跨 calibration/holdout，避免数据泄漏。
- calibration 用于冻结 Prompt、策略和阈值，holdout 只在冻结后评估。
- 每个独立 generation attempt 计一个输出，质量任务重试不增加统计分母。
- 人工标注采用双评分员加仲裁；缺失或分歧不得静默视为通过。
- 报告分开给出 calibration、holdout、总体、分层结果、样本量和置信区间。
- B2 的 30 输出 shadow pilot 只能验证协议链路，不能替代阶段 C 恢复准入集。

恢复评测集至少覆盖：

- 单家具缺失。
- 单家具位置漂移。
- 局部线框或材质异常。
- 多家具缺失。
- 房间类型错误。
- 相机/透视漂移。
- 门窗缺失、意外新增和位置漂移。
- 空白、损坏和 provider 瞬时失败。
- bbox 与主要开口交叠。
- Q3 timeout、invalid 和低置信度。
- 修复改善目标但破坏 bbox 外区域的对抗样本。

样本必须包含：

- 期望动作标签。
- expected object ID。
- 可修复 bbox 或“不应局部修复”标签。
- A 是否可交付。
- B 是否改善目标。
- B 是否出现保护区漂移。
- 最终应选择的候选或失败原因。

### 16.2 分层验证

1. **契约层**：canonical hash、schema、坐标转换、供应商 payload golden。
2. **决策层**：issue 组合到动作的全矩阵测试。
3. **比较层**：人工构造像素变化、开口漂移和目标改善 fixture。
4. **故障层**：超时、重复任务、claim 丢失、事务回滚和崩溃恢复。
5. **plan_only 实流量**：验证动作分布、预计成本和误触发。
6. **execute 固定集**：真实 generation/repair 调用和人工盲评。

### 16.3 工程门槛

- 输入相同且策略相同，decision hash 100% 稳定。
- 禁止动作的误执行为 0。
- 超出次数、成本或 deadline 后新增供应商调用为 0。
- bbox payload 与供应商已验证结构一致率 100%。
- B 出现硬漂移时被选择的比例为 0。
- crash/retry 场景重复付费调用为 0。
- selected provenance 必填字段完整率 100%。

### 16.4 生产准入门槛

具体百分比在评测集样本量和人工标签冻结后写入准入记录，不在实现前臆定。至少必须证明：

- 局部修复相对 A 显著提高目标问题解决率。
- 保护区结构保真达到上位规格要求。
- 全局重生成对全局问题有正收益。
- 自动动作误触发处于可接受范围。
- 最终结构错误率、P95、单位成功成本和无结果率满足产品门槛。
- `execute` 相比 `plan_only` 的收益足以覆盖新增成本与时延。

未满足任一门槛时保持 `plan_only`，不得以“代码已完成”替代生产准入。

## 17. 发布与回退

### 17.1 发布顺序

1. 完成 C1-C4 的契约、存储、bbox 和比较能力。
2. 以 `off` 部署，验证无现有链路漂移。
3. 开启内部 `plan_only`，不增加供应商调用。
4. 完成 plan_only 动作分布与成本评审。
5. 在固定评测集开启 `execute`，不接真实用户。
6. B2 与阶段 C 均 `GO` 后，小比例内部租户灰度。
7. 逐步扩大，持续监控漂移拒绝、无结果、成本和 P95。

### 17.2 回退

- `execute` 可立即切回 `plan_only`。
- `plan_only` 可立即切回 `off`。
- 回退只影响新 job；已创建 job 继续使用冻结快照。
- 回退不得删除已产生的 attempts、reports、decisions 和 candidates。
- 不提供回退 PBR 或旧 refiner 的入口。

## 18. 迁移与旧实现处置

| 当前实现 | 阶段 C 处置 | 最终处置 |
|---|---|---|
| 生成后立即 selected | `execute` 改为 candidate-first；`off/plan_only` 保持兼容 | 生产只保留 candidate-first |
| `_maybe_refine()` / `refine` attempt | `execute` 前置校验禁止共存，不扩展 | 阶段 D 删除 |
| `ai_enhanced` variant | 数据迁移为 `ai_primary`，停止新 writer | 删除旧常量与兼容代码 |
| 自由 `extra_edit_parameters` | 适配器边界改由 `RepairRegionV1` 构造 | 删除业务层自由透传 |
| selected-only 质量事件 | 抽取候选评测服务；保持 selected 审计事件 | 统一候选和最终资产评测入口 |
| 已删除的 PBR/Blender 在线运行时 | 不恢复、不回退 | 保持删除状态 |
| Liblib 现役协议与 factory 接线 | `execute` preflight 拒绝，不新增阶段 C 调用或回退 | 按上位规格 §23.1 在阶段 D 物理删除 |
| Q3 shadow-only | 默认继续 shadow，不阻断 `execute` | 准入后切换 `enforce` 参与硬闸 |

系统尚未正式上线，因此不保留新增 `ai_enhanced` 或 `refine` 数据的兼容 writer；已有本地测试数据使用一次性迁移清理。

## 19. 风险与缓解

| 风险 | 影响 | 缓解 |
|---|---|---|
| Q3 尚未正式准入 | 错误动作或误杀 | 默认 shadow；仅切换 enforce 时要求 GO |
| bbox 外区域被供应商改动 | 结构损坏 | 保护区硬闸，漂移即拒绝 B |
| 单 bbox 无法解决复杂问题 | 修复无效 | 首版只处理单对象，复杂问题升级全局重生成 |
| Q3 与像素指标结论冲突 | 候选不确定 | 硬漂移优先，其他冲突返回 uncertain |
| 成本和时延扩大 | 用户体验下降 | 次数、成本、deadline 三重硬上限 |
| worker 崩溃造成重复付费 | 成本与审计风险 | write-ahead、provider receipt、幂等输入 hash |
| 旧 refiner 与新 repair 双调用 | 成本和行为漂移 | execute preflight 强制互斥 |
| 备用模型能力不等价 | 隐性降级 | 独立 spike、评测和配置 hash |
| 报告或策略版本漂移 | 不可复算 | job 冻结、canonical hash、insert-only 决策 |

## 20. 阶段退出条件

阶段 C 只有同时满足以下条件才算完成：

1. `off`、`plan_only`、`execute` 契约和配置已实现并冻结。
2. 恢复决策可复算、可审计，错误码和动作矩阵完整。
3. 候选优先流程、单 bbox 修复、一次全局重生成和候选裁决可运行。
4. 保护区漂移硬闸可稳定拒绝破坏性修复。
5. 次数、成本、deadline、幂等和 fencing 测试通过。
6. selected provenance 可追溯全部候选、attempt、report 和 decision。
7. `off` 模式对现有阶段 B 链路无行为回归。
8. plan_only 证据完成并形成阶段 C 准入记录。
9. B2 和阶段 C 均达到 `GO` 后，才可把生产默认模式改为 `execute`。

工程任务完成但准入未通过时，阶段 C 状态应记为“功能完成，生产启用阻塞”，而不是“生产完成”。

## 21. 第一轮设计审核与修订

2026-07-26 对照上位规格、阶段 B 设计和当前 worktree 代码完成第一轮审核，结论为“方向正确，修订后可再次确认”。本轮已回写：

1. `EDIT_UNCERTAIN` 改为 A 可交付时默认选择 A；A 未通过硬闸时不得绕过质量门槛，并同步澄清上位规格 §10.4。
2. 从 planner action 删除 `RETRY_PROVIDER`，删除 `max_provider_retries_per_attempt`；rate limit 恢复固定为同 attempt transport 行为。
3. Q3 运行错误复用既有 `quality_vlm_*` 代码，删除 generic unavailable 同义码；示例家具码改为 `quality_structure_furniture_missing`。
4. `RepairRegionV1` 明确锚定源候选实际解码画布，并把 coordinate space、源资产 hash、宽高和转换版本纳入 region hash。
5. `decision_hash` 明确包含 mode，`plan_only` 与 `execute` 不共享幂等决策。
6. §3.1 区分已实现的 B1 与仍为 `EXTEND` 的 B2，不把 Q3 描述成已准入能力。
7. 补齐重试窗口关闭与配额冲正语义，保持现有额度规则不变。
8. 阶段 C 评测复用 B1 manifest/schema/annotation/scoring、户型族隔离、双评分员和仲裁流程。
9. 冻结 `EditComparisonMetricsV1` 的坐标、预处理、像素/边缘/开口和目标改善定义。
10. 明确最终裁决必须单事务原子完成；无法合并时必须先用持久化 commit intent 和故障注入证明可恢复。
11. plans C1 增加后端全量 pytest，C3-C9 同步增加对应验收项。
12. 能力字段名对齐实际代码的 `supports_bbox_edit` 和 `supports_mask_edit`，Liblib 表述对齐当前仍在 factory 接线的现役协议事实。

相邻但不属于阶段 C 的风险：当前 B2 worktree 删除了资产落库前的最终线框泄漏 hard check，只保留 Q2/Q3 shadow 记录，与阶段 B 设计 §6.2“既有 hard check 不删除、不放宽”存在冲突。该问题必须在 B2 合并或阶段 C 开工前独立裁决；本设计修订不通过改动 B2 代码来掩盖该风险。
