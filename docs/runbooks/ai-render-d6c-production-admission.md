# AI-RENDER-600 D6-C 公开生产质量准入

状态: C0 付费前 readiness 已完成；公开生产阻塞，等待 C1 准入口径决策

对应计划：[D6-C 公开生产质量准入实施计划](../superpowers/plans/2026-07-28-task-ai-render-600-d6-c-production-quality-admission-implementation-plan.md)

## 1. 当前结论

2026-07-28 完成 D6-C C0 纯离线检查，结论为：

```text
BLOCKED_BEFORE_PAID_RUN
```

本结论表示当前证据尚不允许启动新的 calibration 或 holdout。检查过程没有调用万相、
Qwen 或其他供应商，没有生成图片，新增供应商费用为 0。D6-B 对三个 fixture 的 15 元授权
不覆盖 D6-C，不得复用。

## 2. 冻结输入

| 输入 | SHA-256 |
| --- | --- |
| `eval/manifests/stage-c-recovery-execute-v1.json` | `244c3059f2c48c5b51c3bf16c0781915d2f1833a5236a80df37445d1d7c5d1cf` |
| `runs/stage-c/stage-c-calibration-v1/calibration-summary.json` | `0cc99e1e8d6c4f9ee22f5881e5dfcd8241866cc8a9b3e10114d86e227d42c4e5` |
| `runs/stage-c/stage-c-calibration-v1/c9-r1-conservative-replay-v1.json` | `973d72d6c08fcc38e0fd2bd4f47214825a388eb383c48ad6ce5d1a35cc892503` |

本地确定性报告位于 `apps/api/runs/d6c/readiness-v1.json`，SHA-256 为
`c7ef5796c2061d39bbe08820d7b60cbd2115aa25352583b3b5b478c38247e631`。`runs/` 为本地证据
目录，不作为源码提交；输入 hash、报告 hash 和结论在本 runbook 中归档。

## 3. 样本与统计能力

现有固定集为 18 case/54 输出，其中 calibration 13 case/39 输出、holdout 5 case/15
输出。上位设计建议不少于 100 case/300 输出。

假设每张图片全部通过，单侧 95% Wilson 下界仍为：

| 范围 | 输出数 | 全通过时下界 |
| --- | ---: | ---: |
| calibration | 39 | 93.51% |
| holdout | 15 | 84.72% |
| 固定集合计 | 54 | 95.23% |
| 设计建议样本 | 300 | 99.11% |

因此当前固定集不能证明推荐的 98% 成功率或 99% 保护率。该结论与图片实际得分无关，
不能通过重复生成同一小样本修复。

## 4. 硬阻断项

readiness 工具确认以下阻断：

- 固定集低于 100 case/300 输出建议量，且 calibration、holdout 和合计样本的统计能力不足。
- 当前 scorer 仍输出 `stage-c-recovery-calibration-summary-v1/EXTEND`，尚无
  `summary-v2/READY_FOR_HOLDOUT` scorer。
- 旧 calibration 缺少 8 个必需问题组、局部修复正例和 12 次调用的完整成本证据。
- C9-R1 仅为 `internal_rehearsal_only/operational_disposition_only`，不是生产运行时策略
  freeze。
- 生产质量、无结果、P95 和单位成功成本阈值尚未冻结。
- 不存在可供 holdout 使用的双人批准 freeze。
- D6-C 的新外发授权和付费批次成本上限均未取得或冻结。

任一项未满足时，都不得启动付费运行或以旧 `EXTEND` summary 绕过 holdout 门禁。

## 5. C1 决策顺序

1. 冻结发布层级：公开生产自动交付，或专用范围加人工复核的受控试运行。
2. 决定扩充到不少于 100 case/300 输出，或明确批准小样本只支撑较低发布层级；不得把
   小样本写成满足 98%/99% 生产门槛。
3. 冻结结构/Q3、成功率、保护率、无结果率、P95 和单位成功成本阈值。
4. 将保守裁决实现为版本化运行时策略，并实现 `summary-v2` scorer 与双人 freeze 工具。
5. 以上付费前门禁全部通过后，再展示脱敏外发范围、输出数和最大费用并取得新的明确授权。

## 6. 执行与验证

```sh
cd apps/api
uv run pytest tests/scripts/test_d6c_admission_readiness.py \
  tests/scripts/test_run_stage_c_execute_fixed_set.py \
  tests/scripts/test_stage_c_recovery_scoring.py
uv run ruff check scripts/d6c_admission_readiness.py \
  tests/scripts/test_d6c_admission_readiness.py
uv run python scripts/d6c_admission_readiness.py \
  --manifest eval/manifests/stage-c-recovery-execute-v1.json \
  --calibration-summary runs/stage-c/stage-c-calibration-v1/calibration-summary.json \
  --conservative-replay runs/stage-c/stage-c-calibration-v1/c9-r1-conservative-replay-v1.json \
  --expected-manifest-sha256 244c3059f2c48c5b51c3bf16c0781915d2f1833a5236a80df37445d1d7c5d1cf \
  --expected-calibration-summary-sha256 0cc99e1e8d6c4f9ee22f5881e5dfcd8241866cc8a9b3e10114d86e227d42c4e5 \
  --expected-conservative-replay-sha256 973d72d6c08fcc38e0fd2bd4f47214825a388eb383c48ad6ce5d1a35cc892503 \
  --out runs/d6c/readiness-v1.json
```

结果：`35 passed`，Ruff 通过；确定性报告结论与本 runbook 一致。
