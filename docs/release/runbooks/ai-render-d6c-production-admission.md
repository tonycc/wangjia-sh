# AI-RENDER-600 D6-C 公开生产质量准入

状态: C0-C1 已完成，C2-C3 延期；执行入口转 AI-RENDER-610 受控 production 上线

对应计划：[D6-C 公开生产质量准入plans](../superpowers/plans/2026-07-28-task-ai-render-600-d6-c-production-quality-admission-implementation-plan.md)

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

本地确定性报告位于 `apps/../development/api-integration/runs/d6c/readiness-v1.json`，SHA-256 为
`c7ef5796c2061d39bbe08820d7b60cbd2115aa25352583b3b5b478c38247e631`。`runs/` 为本地证据
目录，不作为源码提交；输入 hash、报告 hash 和结论在本 runbook 中归档。

C1 完成后的最新报告位于 `apps/../development/api-integration/runs/d6c/readiness-c1-v2.json`，SHA-256 为
`099ba48a0ae810edaaf8a0bf73a5417d25e85967334bb88da8235d7574edcf4d`。新增冻结输入
`d6c-controlled-manual-review-v1.json` 的 SHA-256 为
`cdcf33be03ea8560a8510ebaaed8702ea2651bab611164263124d80555dccca9`。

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
  tests/scripts/test_stage_c_recovery_scoring.py \
  tests/scripts/test_freeze_stage_c_calibration.py
uv run ruff check scripts/d6c_admission_readiness.py \
  scripts/stage_c_recovery_scoring.py \
  scripts/score_stage_c_recovery_calibration.py \
  scripts/freeze_stage_c_calibration.py \
  tests/scripts/test_d6c_admission_readiness.py \
  tests/scripts/test_stage_c_recovery_scoring.py \
  tests/scripts/test_freeze_stage_c_calibration.py
uv run python scripts/d6c_admission_readiness.py \
  --manifest eval/manifests/stage-c-recovery-execute-v1.json \
  --calibration-summary runs/stage-c/stage-c-calibration-v1/calibration-summary.json \
  --conservative-replay runs/stage-c/stage-c-calibration-v1/c9-r1-conservative-replay-v1.json \
  --admission-profile eval/policies/d6c-controlled-manual-review-v1.json \
  --expected-manifest-sha256 244c3059f2c48c5b51c3bf16c0781915d2f1833a5236a80df37445d1d7c5d1cf \
  --expected-calibration-summary-sha256 0cc99e1e8d6c4f9ee22f5881e5dfcd8241866cc8a9b3e10114d86e227d42c4e5 \
  --expected-conservative-replay-sha256 973d72d6c08fcc38e0fd2bd4f47214825a388eb383c48ad6ce5d1a35cc892503 \
  --expected-admission-profile-sha256 cdcf33be03ea8560a8510ebaaed8702ea2651bab611164263124d80555dccca9 \
  --out runs/d6c/readiness-c1-v2.json
```

当前结果：`46 passed`，Ruff 通过；确定性报告结论与本 runbook 一致。C0 历史执行为
`35 passed`。

## 7. C1 受控准入口径

C1 冻结 `controlled_manual_review`：

- 只允许专用内部范围，人工复核覆盖率 100%，自动用户交付关闭。
- 18 case/54 输出仅用于受控运行证据；公开生产仍要求扩样，不豁免 98%/99% 门槛。
- calibration P95 不高于 180 秒，完整计费输出平均成本不高于 0.50 元。
- calibration/holdout 供应商费用停止线分别为 15 元/6 元，但停止线不构成外发授权。
- 人工可交付率不低于 90%，无结果率不高于 10%；未知标签、未知成本、意外重复付费和
  provenance 缺失必须为 0。
- 11 个问题组全部覆盖，至少一个局部修复正例，可交付率与目标改善率均为 100%、保护区
  漂移率 0%。
- 全局重生成和备用模型关闭；没有正收益证据时不进入受控策略。

新增 `summary-v2` scorer 与双人 freeze 工具。旧 calibration 按新 profile 复核仍为
`EXTEND`；合成完整证据可进入 `READY_FOR_HOLDOUT`，观察到局部修复保护区漂移则为
`NO_GO`。freeze 只接受两个不同批准 alias，并已通过现有 holdout fail-closed 门禁回归。

C1 定向回归 `46 passed`，Ruff、OpenAPI drift、旧链扫描（1057 tracked 文件、16 条
allowlist）和 `git diff --check` 通过；供应商调用、图片生成和费用均为 0。

## 8. C2/C3 延期决定

2026-07-28 用户决定跳过 C2，以尽快推进上线。C2/C3 保持“延期、未执行”，阶段 C 继续
为 `EXTEND`，最新 readiness 继续为 `BLOCKED_BEFORE_PAID_RUN`。

后续转入
[AI-RENDER-610 受控生产环境上线](../superpowers/plans/2026-07-28-task-ai-render-610-controlled-production-launch-implementation-plan.md)：
先以 recovery `off` 部署 production，再对专用租户做最小受控演练。该路径不构成
`READY_FOR_HOLDOUT`、阶段 C `GO`、普通用户自动交付或 D7-B 完成。
