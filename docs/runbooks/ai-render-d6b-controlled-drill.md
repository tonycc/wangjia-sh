# AI 渲染 D6-B 专用内部租户受控演练

状态: 已完成（2026-07-28；INTERNAL_DRILL_PASS）

执行日期：2026-07-28

任务计划：[AI-RENDER-600 D6-B 专用内部租户受控演练实施计划](../superpowers/plans/2026-07-28-task-ai-render-600-d6-b-internal-controlled-drill-implementation-plan.md)

## 1. 固定边界

- 专用租户：`ai-render-d6b-internal-v1`
- 内部用户：`ai-render-d6b-internal-runner`
- 样例：3 个脱敏 calibration fixture，覆盖客厅、卧室、厨房；不读取 holdout
- 每场景：generation 最多 1 次、repair 最多 1 次、禁止 A2、禁止备用模型
- 每场景恢复预算：250 分；deadline：600 秒
- quality VLM 单次预算上界：100 分；批次停止线：1500 分
- 通知、重新生成和用户自动交付均关闭
- 无论成功或异常，结束时必须验证 `execute -> plan_only -> off`，最终保持 `off`

真实 token 单价不会被替换。`max_call_cost_fen` 只作为付费调用前的预算上界；attempt 仍保留
真实 `unit_price_snapshot_json` 和 `usage_json`，报告优先按实际 token usage 核算成本。

## 2. 准备结果

初次只读 preflight 按预期阻断，发现以下非专用租户仍为 `execute`：

```text
q3-pilot-stage-c-execute-v1
stage-c-execute-v1
system_default
```

执行隔离准备后，三个租户均已降为 `plan_only`，专用租户以 `plan_only` 创建。准备证据：

```text
manifest_sha256:
38afd80cc29c9d7ab1128cee5ea817ad5d17edc454794c0ae13c86f1bd5e7e02

recovery_policy_hash:
9b7058eccb21389be8059cfd96fca60d1c7560e27239a46ec630b028c4703311

quality_model_config_hash:
dd8b0632f910e7ee8a684a3b7cf1dd2eb1fdfd7ff7f5490fd1b807f9330ec44f
```

准备后的 `preflight --require-prepared` 结论为 `READY`，非专用 `execute` 租户为 0。

## 3. 外发风险与授权

真实执行会把三个脱敏 fixture 派生的房间结构、白模、Semantic、instance/depth 等控制图
发送到当前配置的第三方万相模型，并把效果图和控制图发送给当前配置的 Qwen quality VLM。
数据不来自真实用户，不包含手机号、账号、密钥或商业项目户型，但仍属于向第三方服务发送
具体图像与结构载荷，并会产生最多 15 元的供应商费用。

因此真实执行必须由用户在知悉上述范围后明确授权。授权后运行：

```sh
cd apps/api
uv run python scripts/run_d6b_controlled_drill.py execute \
  --label d6b-20260728-r1 \
  --confirm-paid-calls D6B-INTERNAL-ONLY
```

不得改用其他脚本、扩大 case 数、改用 holdout 或绕过确认参数。

## 4. 人工确认

真实执行报告写入 gitignored 目录：

```text
apps/api/runs/d6b/d6b-20260728-r1/drill-report.json
```

每个输出优先导出 selected；系统失败但保留 candidate 时导出最后一个真实候选到同目录的
`review/`，无需再次调用模型。已有任务全部终态且专用租户为 `off` 时，可使用严格只读命令
重建报告和评审图：

```sh
uv run python scripts/run_d6b_controlled_drill.py refresh-report \
  --label d6b-20260728-r1
```

该命令拒绝任何 `execute` 租户和非终态任务，不进入 worker 或供应商调用。逐图确认命令：

```sh
uv run python scripts/run_d6b_controlled_drill.py review \
  --report runs/d6b/d6b-20260728-r1/drill-report.json \
  --case-id <case-id> \
  --reviewer lead-01 \
  --decision PASS \
  --note "<人工确认说明>"
```

人工结论只允许 `PASS`、`FAIL` 或 `STOP`。三个真实输出全部为 `PASS` 且回退成功时，报告
才会形成 `INTERNAL_DRILL_PASS`；该结论仍不是阶段 C `GO`。

### 4.1 本次演练记录

- run label：`d6b-20260728-r1`
- 三个输出人工结论：`lead-01` 全部 `PASS`
- 系统结果：客厅 `selected/Q3 PASS`；卧室、厨房 `candidate/Q3 FAIL`
- 最终结论：`INTERNAL_DRILL_PASS`
- 回退：`execute -> plan_only -> off`
- 原始报告 SHA-256：
  `9a95183b5c94cc432434cfe26419ca46b364a590980ae4f707d9013282443907`

卧室和厨房属于人工可交付但 Q3 拒绝的 false negative。本次结论只完成内部链路演练，
不改变阶段 C `EXTEND`，不得据此启用真实用户自动交付。

## 5. 停止与恢复

runner 在异常和正常路径均使用 `finally` 回退。真实命令未获授权或未启动时，专用租户保持
`plan_only`；真实执行结束后保持 `off`。发现无法回退时不得重试真实调用，应先手工将专用
租户设为 `off` 并检查所有租户的有效恢复模式。
