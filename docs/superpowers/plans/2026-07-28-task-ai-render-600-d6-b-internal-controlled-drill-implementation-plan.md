# AI-RENDER-600 D6-B：专用内部租户受控演练实施计划

状态: 已完成（2026-07-28；3 个真实输出均由 lead-01 判定 PASS，结论 INTERNAL_DRILL_PASS）

任务编号：AI-RENDER-600 D6-B

上位计划：[AI-RENDER-600 阶段 D AI 唯一在线链切换实施计划](2026-07-27-task-ai-render-600-ai-only-online-cutover-implementation-plan.md)

前置任务：[AI-RENDER-600 D6-A 自动化工程验收实施计划](2026-07-28-task-ai-render-600-d6-a-automated-engineering-acceptance-implementation-plan.md)

## 1. 目标与边界

为 AI 唯一在线链执行一次最多 3 个输出的专用内部租户真实 `execute` 演练，逐输出记录
generation、repair、quality VLM、selected、失败码、成本、时延和 provenance，并完成
`execute -> plan_only -> off` 回退。

本任务只使用 calibration fixture，不读取或运行 holdout，不向真实用户自动交付，不启用
普通租户 `execute`，不产生阶段 C `GO`，不为凑齐 repair 或失败路径额外生成图片。

## 2. 审计结论

- [x] D6-A 自动化工程验收通过，后端全量、两端和静态门禁已有证据。
- [x] C9-R1 要求 D6-B 固定 `max_generation_attempts=1`、清空备用模型并逐输出人工确认。
- [x] 当前 `system_default` 和两个历史阶段 C 租户仍为 `execute`，不满足专用租户隔离门槛。
- [x] 当前模型单图价格包含 `pricing_version` 元数据；D6-A 价格解析需兼容明确元数据。
- [x] 当前 quality VLM 使用 token 计价但未冻结单次成本上界，不能直接通过 execute 硬预算。
- [x] 当前仓库没有 D6-B 专用批次、总成本停止条件、自动回退和人工确认记录工具。

## 3. 冻结参数

| 参数 | 冻结值 |
| --- | --- |
| 专用租户 | `ai-render-d6b-internal-v1` |
| 内部用户 | `ai-render-d6b-internal-runner` |
| 样例范围 | 3 个 calibration fixture；living room、bedroom、kitchen 各 1 |
| `max_generation_attempts` | `1`，禁止 A2 和备用模型 |
| `max_repair_attempts` | `1` |
| 恢复预算 | 每场景 `250` 分 |
| quality VLM 单次预算上界 | `100` 分；保留真实 token 单价用于事后成本核算 |
| deadline | 每场景 `600` 秒 |
| 批次总成本停止线 | `1500` 分；3 场景最坏预算上界 `1260` 分 |
| 自动交付 | 关闭；所有输出逐一人工确认 |
| 结束模式 | 无论成功或异常均依次验证 `plan_only`、`off`，最终保持 `off` |

上述成本是演练停止上界，不是供应商报价修改。实际 attempt 继续保留原始
`unit_price_snapshot_json` 和 `usage_json`，报告同时给出实际可计算成本与预算上界。

## 4. 涉及文件或模块

- `apps/api/app/domains/rendering/recovery_budget.py`
- `apps/api/eval/manifests/d6b-controlled-drill-v1.json`
- `apps/api/scripts/run_d6b_controlled_drill.py`
- `apps/api/tests/scripts/test_run_d6b_controlled_drill.py`
- `docs/runbooks/ai-render-d6b-controlled-drill.md`
- 上位阶段计划、MVP 主计划、清理清单、规格索引和 `docs/project-progress.md`

## 5. 实施步骤

- [x] 审计当前租户、模型、恢复模式和非敏感价格配置。
- [x] 创建任务级实施计划并挂接 D6-B。
- [x] 扩展冻结成本解析：允许 `pricing_version` 元数据，并支持显式
  `max_call_cost_fen` 作为 token 模型单次预算上界。
- [x] 创建 3 输出 calibration-only manifest 和版本化冻结参数。
- [x] 实现 D6-B runner：只读 preflight、专用租户准备、其他租户 execute 零容忍、
  批次/成本停止条件、幂等续跑、自动回退和脱敏报告。
- [x] 实现人工确认记录：每个输出只能为 `PASS`、`FAIL` 或 `STOP`，缺项不得完成 D6-B。
- [x] 补齐 runner、隔离、成本、停止、回退、禁止 holdout 和禁止重复付费回归。
- [x] 运行定向、后端相关回归、Ruff、OpenAPI drift、旧链扫描和 `git diff --check`。
- [x] 执行只读 preflight；通过后准备专用租户并确认所有其他租户非 `execute`。
- [x] 显式执行最多 3 个真实输出；达到停止条件时不得继续后续 case。
- [x] 完成逐输出人工确认并形成“内部演练通过/停止”记录。
- [x] 同步上位计划、MVP 主计划、清理清单、规格索引和项目进度。
- [x] 提交 D6-B 演练准备独立变更。
- [x] 提交真实演练证据与本任务最终状态。

真实执行进展（2026-07-28）：

- 已获三个脱敏 fixture 外发授权，使用 `d6b-20260728-r1` 完成客厅、卧室、厨房各一个
  真实输出；三个任务均终态，未运行 holdout，未触发 repair、A2 或备用模型。
- 客厅为 `SUCCEEDED/selected/Q3 PASS`；卧室、厨房为
  `FAILED/candidate/Q3 FAIL/system_automatic_recovery_exhausted`。三个输出均由
  `lead-01` 判定 `PASS`，后两例明确记录为 Q3 false negative。
- 每个输出各发生一次 generation 和一次 quality VLM；批次预算上界为 `330` 分，按三次
  单图固定价和 Qwen usage 事后估算约 `35` 分，低于用户授权的 `1500` 分。
- 首次证据导出暴露 `StorageDownload.body` 接口适配问题；修复后增加终态任务复用保护、
  失败 candidate 导出和严格只读 `refresh-report`，没有为修复重复生成图片。
- 两次真实执行路径均完成 `execute -> plan_only -> off`；最终专用租户为 `off`，
  `stop_reasons=[]`，报告结论为 `INTERNAL_DRILL_PASS`。gitignored 原始报告 SHA-256 为
  `9a95183b5c94cc432434cfe26419ca46b364a590980ae4f707d9013282443907`。
- 本结论只表示专用内部租户演练闭环完成，不改变阶段 C `EXTEND`，不等于公开生产
  `GO`；卧室、厨房的 Q3 false negative 继续作为 D6-C 前质量风险。

## 6. 验证方式

```sh
cd apps/api
uv run pytest \
  tests/scripts/test_run_d6b_controlled_drill.py \
  tests/domains/rendering/test_recovery_budget.py \
  tests/domains/rendering/test_recovery_config_freeze.py \
  tests/domains/rendering/test_candidate_first_execute.py
uv run ruff check .
uv run python scripts/run_d6b_controlled_drill.py preflight
cd ../..
npm run check:openapi-drift
npm run check:ai-render-retired-paths
git diff --check
```

真实执行命令必须由 runner 的 preflight 输出完整参数摘要，并要求显式
`--confirm-paid-calls D6B-INTERNAL-ONLY`；不得通过普通脚本或管理端临时改配置绕过门禁。

## 7. 停止条件

任一条件命中立即停止后续 case 并回退到 `off`：

1. 非专用租户出现 `execute`。
2. 错误 selected、重复付费 attempt、重复通知、越权或敏感信息进入报告。
3. 单场景动作次数、恢复预算、deadline 或批次总成本超过冻结上限。
4. Q0-Q3、保护区漂移、唯一 selected、provenance、claim token 或 fencing 证据缺失。
5. 无法完成 `execute -> plan_only -> off` 或最终有效模式不是 `off`。

## 8. 完成条件

1. 3 个输出全部终态，或停止条件触发后有明确 `STOP` 记录且没有继续付费。
2. 每个真实输出均有人工作出 `PASS/FAIL/STOP`，没有自动用户交付。
3. 实际调用、成本、时延、selected/失败码和 provenance 可追溯。
4. 回退演练完成，专用租户最终为 `off`，其他租户无 `execute`。
5. 形成“内部演练通过/停止”结论；无论哪种结论都不得写为阶段 C `GO`。
