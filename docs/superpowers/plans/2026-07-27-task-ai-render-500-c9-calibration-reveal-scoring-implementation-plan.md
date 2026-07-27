# AI-RENDER-500 C9：Calibration 揭盲评分实施计划

状态: 已完成（2026-07-27；真实 calibration summary 已生成并验证，结论 EXTEND）

任务编号：AI-RENDER-500 C9

上位计划：[AI-RENDER-500 阶段 C 针对性重试、局部修复与候选裁决实施计划](2026-07-26-task-ai-render-500-targeted-retry-local-repair-implementation-plan.md#c9固定评测准入与生产切换决定)

前置任务级实施计划：[AI-RENDER-500 C9 Calibration 双盲标注与仲裁工具实施计划](2026-07-27-task-ai-render-500-c9-calibration-blind-annotation-tool-implementation-plan.md)

## 目标

在双盲 annotation 已完成并冻结后，受控读取 `stage-c-calibration-v1` 的 reveal map，将 39 条
人工终值与 63 个真实候选、39 个 scene 和对应 attempts 严格配对，形成脱敏、可复算的
calibration 评分报告。本任务只给出 calibration 事实和后续阻塞项，不运行受控故障重放、
不冻结最终配置、不运行 holdout，也不把 calibration 包装为正式 `GO`。

## 涉及文件和模块

- `apps/api/scripts/stage_c_recovery_scoring.py`：冻结输入配对、候选/选图/问题组指标和
  Wilson 区间的纯逻辑。
- `apps/api/scripts/score_stage_c_recovery_calibration.py`：读取内部 bindings 和数据库 attempt
  证据、输出脱敏 calibration summary 的 CLI。
- `apps/api/eval/schemas/stage-c-recovery-calibration-summary-v1.json`：评分报告冻结契约。
- `apps/api/tests/scripts/test_stage_c_recovery_scoring.py`：身份漂移、未知值、选图、候选收益、
  成本时延、敏感字段和 schema 测试。
- `apps/api/eval/annotations/README.md`：补充定稿后揭盲评分命令与输出边界。
- `apps/api/runs/stage-c/stage-c-calibration-v1/calibration-summary.json`：git-ignore 的真实评分
  结果。
- `docs/superpowers/plans/2026-07-26-ai-render-500-stage-c-admission-record.md`：写入真实
  calibration 指标与剩余阻塞。
- 上位计划和本任务计划：同步真实状态。

## 开发步骤

- [x] 校验 annotation、reveal map、bindings 的 schema version、eval set、split、输出身份和
  panel 集合完全一致；重复、缺失或候选身份漂移 fail-closed。
- [x] 按 action/问题组统计可交付率、目标改善率、保护区漂移率、人工最终选择、系统最终选图
  正确率、误接受和误失败；`unknown` 单独计数，不进入通过分子。
- [x] 复用冻结 Wilson 口径报告比例的点估计、分母和单侧 95% 区间；分母不足时显式标记
  `INSUFFICIENT_SAMPLE`。
- [x] 从 bindings 对应 scene 读取 attempts，严格统计 generation/quality 调用数、成功率、
  成本、P50/P95、重复付费与 provenance 完整率，不输出内部 ID、URL、Prompt 或供应商
  request。
- [x] 冻结 summary schema；报告 required problem groups 覆盖、局部修复样本和 holdout
  阻塞，calibration 不直接产生正式 `GO`。
- [x] 运行定向 pytest、Ruff、schema 和 OpenAPI 漂移检查，生成真实 summary。
- [x] 更新准入记录、上位计划与本任务状态并提交；真实输入和 summary 保持 git-ignore。

## 验证方式

```sh
cd apps/api
uv run pytest tests/scripts/test_stage_c_recovery_scoring.py \
  tests/eval/test_stage_c_recovery_evaluation.py tests/scripts/test_eval_stats.py
uv run ruff check scripts/stage_c_recovery_scoring.py \
  scripts/score_stage_c_recovery_calibration.py \
  tests/scripts/test_stage_c_recovery_scoring.py
npm run check:openapi-drift
```

## 上下游影响

- 上游是 SHA-256 已冻结且 schema 合法的双盲 annotation、原始 reveal map、bindings 和不可变
  attempt/asset/decision 证据。
- 下游是受控故障重放、calibration 配置/阈值冻结、一次性 holdout 和正式
  `GO | EXTEND | NO-GO`。
- 当前真实 calibration 没有局部修复候选；该指标必须报告为无样本，不能用全局重生成数据
  代替。
- 本任务不修改恢复策略、模型、Prompt、价格、数据库、API 或生产模式。

## 实施结果

- 四个冻结输入 hash 校验通过，39 个输出、63 个 panel 与数据库证据严格配对；真实 summary
  通过 `stage-c-recovery-calibration-summary-v1` schema 与敏感字段扫描，SHA-256=
  `0cc99e1e8d6c4f9ee22f5881e5dfcd8241866cc8a9b3e10114d86e227d42c4e5`。
- 系统最终选图与人工终值一致 11/39；系统无结果 12/39，人工无结果 6/39。24 个全局重生成
  候选人工可交付 0、人工最终选择 0，当前配置未观察到全局重生成正收益。
- 128 个 attempt 的 P50=70767 ms、P95=133226.8 ms；116 个 attempt 可计算成本下界
  CNY 5.8051644，12 个 generation attempt 缺 usage，单位成功成本不可判定。
- 意外重复付费调用 0，允许的 invalid-response 补偿调用 2，成功后再次付费 0；selected
  provenance 27/27 完整。
- 自然 calibration 只直接覆盖要求问题组 3/11，局部修复候选为 0，人工终值三态字段含
  75 个显式 `unknown`。summary 结论为 `EXTEND`，当前配置不得冻结或运行 holdout。
- Ruff、真实 summary schema/脱敏检查、OpenAPI 漂移检查通过；定向 pytest 共 47 项通过。
