# AI-RENDER-500：阶段 C 恢复准入记录（框架）

> 日期：2026-07-26
> 范围：阶段 C 恢复决策层、工程门槛与真实 calibration fixed-set（设计 §16.2 第 1-6 层）
> 结论：`EXTEND`（工程层、真实 calibration 输出与双盲人工定稿已就绪；execute 生产启用仍受揭盲评分、配置冻结、受控故障重放与 holdout 阻塞）
> hard gate / execute：保持关闭，默认 `off`/`plan_only`

## 证据范围

本记录包含确定性决策/契约/比较层、plan_only 实流量、calibration split 的真实 execute generation/repair 调用和双盲人工定稿。B2 已在上位 AI-RENDER-400 计划中取得正式人工准入 `GO`；calibration 尚未完成揭盲评分、受控故障覆盖与配置冻结，holdout 尚未运行，不能以人工定稿完成替代阶段 C 生产准入证据。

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
| crash/retry 重复付费调用为 0 | 部分 | write-ahead + input hash 幂等与 candidate-first pipeline 接线已实现；真实崩溃恢复样本待 fixed-set execute 留证 |
| selected provenance 必填字段完整率 100% | 部分 | C8 唯一 selected fencing 事务已接入 pipeline；真实 fixed-set 证据待采集 |

## 生产准入门槛（§16.4）—— 当前不可判定

| 门槛 | 状态 | 说明 |
| --- | --- | --- |
| 局部修复相对 A 显著提高目标问题解决率 | 不可判定 | 需 execute 固定集真实 repair + 人工盲评（第 6 层） |
| 保护区结构保真达标 | 不可判定 | 阈值 `EditComparisonPolicyV1` 初值未经真实样本校准 |
| 全局重生成对全局问题有正收益 | 不可判定 | 需 A2 真实重生成评测 |
| 自动动作误触发可接受 | 部分（第 5 层已采集） | plan_only 实流量分布：30 决策中 ACCEPT 33% / GLOBAL_REGENERATE 60% / DEFER 7%；恢复动作率 60% 与同批 Q3 FAIL 率（60%）一致，未见明显误触发；但 LOCAL_BBOX_REPAIR 未触发（线框已降级 shadow，局部家具 issue 不足），局部修复误触发面待 execute 真实批评估 |
| 最终结构错误率/P95/单位成本/无结果率 | 不可判定 | 需 execute 真实链路 |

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
- 本节当前证明真实输出、盲评材料与人工真值完整，不判断 repair 收益、漂移、选图正确率、
  成本/P95 或阶段 C GO；这些指标等待正式揭盲评分、受控故障重放和后续 holdout。

## 决策与后续

决定为 `EXTEND`：阶段 C 工程层（契约、决策矩阵、保护区比较、plan_only 编排、execute 编排核心、预算与备用模型决策路径）已实现并通过确定性测试，但**不构成生产准入**。

生产 `execute` 启用必须同时满足（设计 §5.4、§20）：

1. **B2 正式人工准入结论为 `GO`**（已满足；以 AI-RENDER-400 上位计划记录为准）；
2. **阶段 C execute 固定集真实评测达标**（§16.2 第 5-6 层 + §16.4 全部门槛）；
3. 主/修复模型配置冻结并具备价格快照；
4. 保护区漂移硬闸已启用且不可配置跳过；
5. 旧 refiner 已关闭；
6. 配置发布双人复核 + 一键切回 plan_only/off。

未满足前，AI-RENDER-500 标记为「**功能完成，生产启用阻塞**」，不得标记为生产已完成；不得以「代码已完成」替代生产准入。

### 阶段 C execute 准入的剩余清单

1. candidate-first pipeline 分流已接入：generation A 先落 candidate、同步 Q0-Q3 质量闸、真实付费 repair attempt、A2 全局重生成和唯一 selected fencing 事务均走同一主链；
2. plan_only 实流量已采集（§16.2 第 5 层）：动作分布、预计成本和误触发初判见上文；
3. calibration 39 输出与双盲人工定稿已完成；下一步按冻结 annotation 揭盲评分、补齐受控故障重放并冻结配置，再以独立 run 执行 holdout（15 输出，§16.2 第 6 层）；
4. `EditComparisonPolicyV1` 阈值经真实样本校准后提升版本；
5. 灰度发布与回退演练（设计 §17）。
