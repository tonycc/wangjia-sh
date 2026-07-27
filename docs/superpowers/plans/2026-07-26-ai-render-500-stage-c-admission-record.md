# AI-RENDER-500：阶段 C 恢复准入记录（框架）

> 日期：2026-07-26
> 范围：阶段 C 恢复决策层、工程门槛与真实 calibration fixed-set（设计 §16.2 第 1-6 层）
> 结论：`EXTEND`（真实 calibration 揭盲评分已完成并出现明确负向证据；禁止将当前配置作为生产准入配置冻结或运行 holdout，公开生产 `execute` 继续阻塞）
> hard gate / execute：普通租户保持 `off`/`plan_only`；C9-R1 内部演练门已 `PASS`，仅允许继续 D6-A，并按 D6-B 边界准备专用内部租户短时 `execute` 演练

## 证据范围

本记录包含确定性决策/契约/比较层、plan_only 实流量、calibration split 的真实 execute
generation/recovery 调用、双盲人工定稿和正式揭盲评分。B2 已在上位 AI-RENDER-400 计划中
取得正式人工准入 `GO`；当前 calibration 未观察到全局重生成正收益，局部修复和 8 个要求
问题组无真实覆盖，成本证据不完整，holdout 尚未运行，因此阶段 C 继续保持 `EXTEND`。

## 已完成评测层（§16.2 第 1-4 层）

| 层 | 内容 | 结果 |
| --- | --- | --- |
| 契约层 | canonical hash、schema、坐标转换、供应商 bbox_list payload golden | 通过（C1 42 项、C3 60 项定向测试） |
| 决策层 | issue 组合到动作的全矩阵测试 | 通过（`run_stage_c_recovery_eval`，11 case，11/11 命中合法 action） |
| 比较层 | 人工构造像素变化、保护区漂移、目标改善 fixture | 通过（C4 15 项 edit_comparison 测试） |
| 故障层 | 幂等、重复触发、Q3 UNKNOWN 不付费 | 通过（C5/C6 编排测试） |

## 工程门槛（§16.3）

| 门槛 | 结果 | 证据 |
| --- | --- | --- |
| 同输入同策略 decision hash 100% 稳定 | ✅ | `decision_hash_stable: True` |
| 禁止动作误执行为 0 | ✅ | `forbidden_action_executions: 0`（Q3 UNKNOWN 绝不 LOCAL_BBOX_REPAIR） |
| 超次数/成本/deadline 后新增付费动作决策为 0 | ✅ | `over_budget_paid_decisions: 0` |
| bbox payload 与供应商已验证结构一致率 100% | ✅ | C3 适配器 golden（单图三层 `bbox_list`） |
| B 硬漂移被选择的比例为 0 | ✅ | C4 `test_drift_rejected_regardless_of_q3_pass` 等 |
| crash/retry 重复付费调用为 0 | ✅ | calibration 意外重复付费 0；2 次 `quality_vlm_response_invalid` 补偿调用均在冻结的一次重试预算内，成功后再次付费 0 |
| selected provenance 必填字段完整率 100% | ✅（计数事实） | calibration 27/27 个 selected 资产完整；比例推断因 n=27 保留 `INSUFFICIENT_SAMPLE` |

## 生产准入门槛（§16.4）—— 当前不可判定

| 门槛 | 状态 | 说明 |
| --- | --- | --- |
| 局部修复相对 A 显著提高目标问题解决率 | 不可判定 | calibration 局部修复候选 0，必须通过受控故障重放补证 |
| 保护区结构保真达标 | 不可判定 | 全局重生成的保护区漂移 24/24 为 `unknown`，局部修复无样本 |
| 全局重生成对全局问题有正收益 | 未观察到正收益 | 24 个 A2 候选人工可交付 0/24，人工最终选择 A2 为 0；n=24 保留 `INSUFFICIENT_SAMPLE`，但正收益分子为 0 |
| 自动动作误触发可接受 | 负向证据 | 系统最终选图与人工终值一致 11/39（28.21%，单侧 95% 下界 18.07%）；系统失败 12 条中人工均选择 primary |
| 最终结构错误率/P95/单位成本/无结果率 | 未达标且成本不完整 | 系统无结果 12/39（30.77%，单侧 95% 上界 43.84%），人工无结果 6/39；端到端 P95 133226.8 ms；116/128 次调用成本可计算，12 次缺 usage，不能判单位成功成本 |

### §16.2 第 5 层：plan_only 实流量分布（2026-07-27 采集）

- 评测批 `stage-c-plan-only-v1`（30 输出，real 模式，recovery.mode=plan_only）：30 selected、30 个 plan_only 决策，0 付费调用、0 状态变更。
- 动作分布：ACCEPT_PRIMARY 10（33%）、GLOBAL_REGENERATE 18（60%）、DEFER 2（7%，Q3 response_invalid）。
- 预计成本：全部 0（plan_only 不占预算，符合设计 §14.2）。
- 误触发初判：60% 全局重生成率与同城 Q3 FAIL 率（60%）一致，未见明显误触发；LOCAL_BBOX_REPAIR 0 触发（线框判定已降级 shadow、局部家具 issue 不足），局部修复动作分布需 execute 真实批补充。

### §16.2 第 6 层：真实 calibration fixed-set（2026-07-27 采集）

- 评测批 `stage-c-calibration-v1`，专用租户 `stage-c-execute-v1`，split=`calibration`：固定 39/39 个基础输出全部终态，27 `SUCCEEDED`、12 `FAILED`；失败输出保留 candidate 并继续进入盲评分母。
- 共 63 个资产（27 `selected`、36 `candidate`），生成 39 条匿名盲评记录与 63 个随机 panel；图片全部可解码，盲评包不含资产 ID、动作、供应商 request、对象路径或 URL。
- 共 128 个 attempt：63 generation、65 quality_vlm；112 `SUCCEEDED`、16 `FAILED`、0 `RUNNING`。首次运行暴露 runner 重复 Q3，修复提交 `cef8973` 后以同一 run 标签幂等续跑；唯一中断重复 attempt 终态化为 `quality_vlm_interrupted`，没有删除证据或重复调用。
- `rater-a`、`rater-b` 已分别完成 39 条独立评分；身份指纹与完整性门禁通过，分歧 0 条，
  39 条均为 `adjudication.status=agree`。定稿 annotation 通过
  `stage-c-recovery-human-annotation-v1` schema，SHA-256=
  `1ed02cd60ffbc406b7ad750272e91a37e2e1991f05a41758ccce5e49011f5b33`。
- 受限 `reveal-map.json` 在 annotation 定稿前未读取；原始 SHA-256=
  `b73ef0deebe143d42adc0200eeda716e3a5f72ddfec970a88b10ab5a993c1a0b`。评分与 run
  产物全部位于 git-ignore 目录。

#### Calibration 揭盲评分

- 正式 summary 使用 annotation、reveal map、bindings、manifest 四个冻结 SHA-256 严格
  配对，并与数据库 scene/asset/attempt/report/decision 一一校验；输出不含内部 ID、URL、
  Prompt 或供应商 request。summary SHA-256=
  `0cc99e1e8d6c4f9ee22f5881e5dfcd8241866cc8a9b3e10114d86e227d42c4e5`。
- 39 条双评全部一致，63 个 panel 包含 39 个 primary 和 24 个
  `GLOBAL_REGENERATE`；没有 `LOCAL_BBOX_REPAIR`。人工最终选择为 primary 33、`none` 6，
  从未选择全局重生成。
- Primary 人工可交付 33/38，1 个 `unknown`；点估计 86.84%，单侧 95% 下界 75.34%。
  全局重生成可交付 0/24；20 个具有明确候选选择的配对中人工偏好全局重生成为 0，
  两项均因 n<30 保留 `INSUFFICIENT_SAMPLE`。
- 系统最终选图与人工终值一致 11/39；27 个系统 selected 中 26 个可判可交付，其中 15 个
  被人工判不可交付、1 个 `unknown`。12 个系统失败输出均存在人工选择的 primary。
- 系统无结果 12/39，人工无结果 6/39。全批端到端 attempt 时长 P50=70767 ms、
  P95=133226.8 ms、max=311939 ms。
- 128 个 attempt 中 116 个具备完整 usage/价格，可计算成本下界 CNY 5.8051644；12 个
  generation attempt 缺 usage，不能补 0 或判定单位成功成本。意外重复付费调用 0，
  允许的 invalid-response 补偿调用 2，成功后再次付费 0。
- Selected provenance 27/27 完整。自然 calibration 只直接命中要求的 3/11 个问题组，
  仍缺 8 组；人工终值共有 75 个三态字段为显式 `unknown`。

#### Calibration 逐例失败归因

- 使用冻结 summary、annotation、reveal、bindings、manifest 及数据库 Q0-Q3/恢复决策生成
  39 条脱敏逐例报告；报告通过
  `stage-c-recovery-calibration-audit-v1` schema 和敏感字段扫描，SHA-256=
  `9f5528a3172faf537024bbe80f3742545b1c7ac0bf076387ef8ff043bf875a8d`。
- `q3_false_negative_primary=22`：人工判 primary 可交付，但 Q3 为 `FAIL/UNKNOWN`；
  `q3_false_positive_selected=15`：系统 selected 被人工判不可交付，但 Q3 为 `PASS`。
- `false_failure_primary_available=12`：12 个系统失败输出全部存在人工选择的 primary；
  `global_regeneration_no_human_benefit=24`：24 个 A2 均被人工判不可交付。
- `system_selection_mismatch=28`，`human_unknown=30`；没有
  `deterministic_human_disagreement`。根因标签按输出可重叠，不作为互斥分母。
- 归因确认当前主要缺口位于 Q3 与人工语义判断之间，以及其后候选裁决产生的级联结果；
  没有证据支持直接放宽 Q3 hard gate。后续必须先针对样本修正质量策略并运行新版本
  calibration。
- fixed-set runner 已增加 holdout fail-closed 门禁：只接受
  `stage-c-recovery-calibration-summary-v2` 的 `READY_FOR_HOLDOUT` 结果及双人批准 freeze，
  并在输出目录、数据库和供应商调用前核对全部输入和配置 hash。当前 v1 `EXTEND` summary
  无法通过。

## 决策与后续

决定为 `EXTEND`：阶段 C 工程层已实现，但 calibration 显示当前全局重生成和最终候选裁决
不具备可接受的人工收益，且局部修复、保护区漂移、问题组覆盖和成本证据不足。当前配置不得
作为生产准入配置冻结，holdout 不得运行。

为尽快完成完整 AI 链路并部署真实演练，阶段 C `EXTEND` 不再阻塞自动化 D6-A 和专用
内部租户 D6-B。C9-R1 已用既有 Q3 报告、63 张 panel 和人工终值完成低成本离线回放：
8 条干净主图建议自动接受、31 条进入人工复核、0 条全局重生成，未重新生成装修图片或新增
人工标签。内部演练门为 `PASS`，但配置只做 run-scoped hash 留证，不等同于 production
freeze，阶段 C 仍为 `EXTEND`。

生产 `execute` 启用必须同时满足（设计 §5.4、§20）：

1. **B2 正式人工准入结论为 `GO`**（已满足；以 AI-RENDER-400 上位计划记录为准）；
2. **阶段 C execute 固定集真实评测达标**（§16.2 第 5-6 层 + §16.4 全部门槛）；
3. 主/修复模型配置冻结并具备价格快照；
4. 保护区漂移硬闸已启用且不可配置跳过；
5. 旧 refiner 已关闭；
6. 配置发布双人复核 + 一键切回 plan_only/off。

未满足前，AI-RENDER-500 标记为「**功能完成，公开生产启用阻塞**」，不得标记为生产已完成；不得以「代码已完成」或“内部演练通过”替代生产准入。

### 内部受控演练例外

本例外只为验证工程链路，不改变 `EXTEND`：

1. 仅专用内部租户和内部账号，普通租户继续 `off/plan_only`；
2. 每批冻结任务数、最大生成次数、成本上限和 deadline；
3. 每个结果由内部人员确认，不向真实用户自动交付；
4. 保持 Q0-Q3、保护区漂移、唯一 selected、provenance、配额和幂等约束；
5. 演练 `execute -> plan_only -> off`，异常时立即停止；
6. 不运行 holdout、不签发 `READY_FOR_HOLDOUT`、不生成阶段 C `GO`。

### 阶段 C execute 准入的剩余清单

1. candidate-first pipeline 分流已接入：generation A 先落 candidate、同步 Q0-Q3 质量闸、真实付费 repair attempt、A2 全局重生成和唯一 selected fencing 事务均走同一主链；
2. plan_only 实流量已采集（§16.2 第 5 层）：动作分布、预计成本和误触发初判见上文；
3. C9-R1 离线回放与最小保守修正已完成，没有生成新装修图片；
4. 下一步进入 D6-A 自动化验收，再准备 D6-B 专用内部租户小批量真实演练；
5. 完整链路稳定后，通过受控故障重放补齐缺失问题组，并只运行一次新 calibration；
6. 新 calibration 达标后冻结配置与 `EditComparisonPolicyV1`，以独立 run 一次性执行
   holdout（15 输出）；
7. holdout 达标且阶段 C 正式 `GO` 后才扩大灰度、允许真实用户自动交付并完成正式生产切换。
