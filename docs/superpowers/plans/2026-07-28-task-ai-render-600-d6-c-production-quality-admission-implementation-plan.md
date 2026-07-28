# AI-RENDER-600 D6-C：公开生产质量准入实施计划

状态: 延期（2026-07-28；用户决定跳过 C2/C3，转 AI-RENDER-610 受控 production 上线）

任务编号：AI-RENDER-600 D6-C

上位计划：[AI-RENDER-600 阶段 D AI 唯一在线链切换实施计划](2026-07-27-task-ai-render-600-ai-only-online-cutover-implementation-plan.md)

前置归档：[D7-A 工程链路与内部演练归档](2026-07-28-task-ai-render-600-d7-a-engineering-internal-archive-implementation-plan.md)

## 1. 目标与边界

只运行一次新的正式 calibration；达标后冻结输入、配置、阈值和双人批准，再通过现有
fail-closed 门禁一次性运行 holdout，形成阶段 C `GO/EXTEND/NO-GO` 与 D6-C 正式质量
准入结论。

本任务不得复用 D6-B 三 fixture 授权扩大外发范围。新 calibration/holdout 会发送更多
脱敏结构和图片并产生供应商费用，必须在固定集、预算和外发范围完整展示后取得新的明确
授权。holdout 只有 calibration 产生 `summary-v2/READY_FOR_HOLDOUT` 并双人冻结后才能
运行。

## 2. 审计结论

- [x] 当前 execute manifest 为 18 case/54 输出：calibration 13 case/39 输出，
  holdout 5 case/15 输出。
- [x] 上位生产设计建议不少于 100 case/300 输出；当前固定集即使全通过，也不足以用单侧
  95% Wilson 界证明 98%/99% 门槛。
- [x] C0 审计时历史 `SUMMARY_SCHEMA` 为 v1 且固定 `EXTEND`；C1 已保留历史输出并新增
  profile 驱动的 `stage-c-recovery-calibration-summary-v2` 裁决。
- [x] holdout runner 只接受 `stage-c-recovery-calibration-summary-v2`、
  `READY_FOR_HOLDOUT` 和双人批准 freeze；现有门禁保持 fail-closed。
- [x] C9-R1 保守策略只做 run-scoped 离线回放，不是 production freeze，也没有改变运行时
  Q3 裁决。
- [x] D6-B 的卧室、厨房再次出现人工可交付但 Q3 拒绝的 false negative。
- [x] 当前没有覆盖 D6-C 新 calibration/holdout 的外发与费用授权。

## 3. 阶段划分

### C0：付费前 readiness

- [x] 实现纯离线 readiness 工具，核对 manifest 样本量、旧 summary、C9-R1、v2 scorer、
  holdout freeze、产品阈值和外发授权门槛。
- [x] 输出确定性的 readiness 报告；任一硬门不满足时结论必须为
  `BLOCKED_BEFORE_PAID_RUN`。
- [x] 增加样本不足、v2 scorer 缺失、旧 summary 非 READY、输入 hash 漂移和无付费调用
  回归。
- [x] 运行定向测试、Ruff、OpenAPI drift、旧链扫描和 `git diff --check`。

### C1：冻结生产准入口径

任务级实施计划：[AI-RENDER-600 D6-C1 受控准入口径冻结实施计划](2026-07-28-task-ai-render-600-d6-c1-controlled-admission-freeze-implementation-plan.md)

- [x] 按尽快上线与成本优先目标冻结为专用范围、100% 人工复核试运行；自动用户交付关闭。
- [x] 在查看新 calibration 标签前冻结结构、Q3、成功率、无结果率、P95 和单位成功成本
  门槛，明确点估计与单侧 95% 置信界口径。
- [x] 冻结 18 case/54 输出只支撑受控运行证据；公开自动交付仍需扩到不少于 100
  case/300 输出，不静默降低上位 98%/99% 门槛。
- [x] 明确采用 100% 人工复核作为受控裁决链，以版本化 profile 冻结动作与发布边界；
  C9-R1 仍只是历史离线建议，不冒充运行时动作。
- [x] 实现 `stage-c-recovery-calibration-summary-v2` scorer 和 freeze 生成/双人批准工具。

### C2：一次新 calibration

状态: 延期（未执行，不计为完成）

- [ ] 冻结新 run label、租户、39 或经批准扩展后的输出集、配置 hash、调用上限、成本上限、
  deadline、脱敏外发范围和异常回退。
- [ ] 取得新的明确外发与费用授权。
- [ ] 运行且只运行一次 calibration；生成盲评包，不读取 holdout。
- [ ] 使用 `rater-a`、`rater-b` 独立标注，`lead-01` 仅处理分歧。
- [ ] 揭盲评分并形成 `READY_FOR_HOLDOUT/EXTEND/NO-GO`。

### C3：一次 holdout 与正式结论

状态: 延期（C2 未执行，不可运行）

- [ ] 仅当 calibration 为 `READY_FOR_HOLDOUT` 时冻结 summary、annotation、reveal、
  bindings、manifest、renderer snapshot、recovery/config hash 和双人批准。
- [ ] 取得 holdout 外发与费用授权并只运行一次 15 输出或经批准扩展后的 holdout。
- [ ] 完成独立盲评和分层评分，形成阶段 C `GO/EXTEND/NO-GO`。
- [ ] 只有阶段 C `GO` 才允许受限灰度；否则回退 `plan_only/off`。

## 4. C0 涉及文件

- `apps/api/scripts/d6c_admission_readiness.py`
- `apps/api/tests/scripts/test_d6c_admission_readiness.py`
- `docs/runbooks/ai-render-d6c-production-admission.md`
- 阶段 D 主计划、MVP 主计划、清理清单、规格索引和项目进度

## 5. C0 验证方式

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
  --admission-profile eval/policies/d6c-controlled-manual-review-v1.json \
  --expected-manifest-sha256 244c3059f2c48c5b51c3bf16c0781915d2f1833a5236a80df37445d1d7c5d1cf \
  --expected-calibration-summary-sha256 0cc99e1e8d6c4f9ee22f5881e5dfcd8241866cc8a9b3e10114d86e227d42c4e5 \
  --expected-conservative-replay-sha256 973d72d6c08fcc38e0fd2bd4f47214825a388eb383c48ad6ce5d1a35cc892503 \
  --expected-admission-profile-sha256 cdcf33be03ea8560a8510ebaaed8702ea2651bab611164263124d80555dccca9 \
  --out runs/d6c/readiness-c1-v2.json
cd ../..
npm run check:openapi-drift
npm run check:ai-render-retired-paths
git diff --check
```

## 6. 完成条件

D6-C 只有在新 calibration、一次性 holdout、双盲人工评估、正式阶段 C 结论和回退记录
全部完成后才能标记完成。C0 readiness 完成只表示付费前阻断条件可机器复核，不代表允许
供应商调用，也不改变当前“公开生产阻塞”状态。

2026-07-28 用户决定跳过 C2；C2/C3 保持延期和未完成，不将受控 production 演练替代为
质量准入。当前执行入口切换为
[AI-RENDER-610 受控生产环境上线](2026-07-28-task-ai-render-610-controlled-production-launch-implementation-plan.md)。

## 7. C0 证据

- readiness 报告结论：`BLOCKED_BEFORE_PAID_RUN`。
- 报告 SHA-256：
  `c7ef5796c2061d39bbe08820d7b60cbd2115aa25352583b3b5b478c38247e631`。
- 付费影响：供应商调用 0、生成图片 0、供应商费用 0 元。
- 验证：D6-C、holdout 门禁和旧 scorer 定向回归 `35 passed`，Ruff、OpenAPI drift、
  旧链静态扫描（1053 tracked 文件、16 条 allowlist）和 `git diff --check` 通过。
- 运行记录：[D6-C 公开生产质量准入](../../runbooks/ai-render-d6c-production-admission.md)。

## 8. C1 证据

- 受控 profile：
  `d6c-controlled-manual-review-v1`，SHA-256
  `cdcf33be03ea8560a8510ebaaed8702ea2651bab611164263124d80555dccca9`。
- 最新 readiness 仍为 `BLOCKED_BEFORE_PAID_RUN`，但 v2 scorer、人工复核边界、阈值和
  成本停止线缺口已关闭；报告 SHA-256 为
  `099ba48a0ae810edaaf8a0bf73a5417d25e85967334bb88da8235d7574edcf4d`。
- 定向回归 `46 passed`；Ruff、OpenAPI drift、旧链扫描和 `git diff --check` 通过。
- 付费影响：供应商调用 0、生成图片 0、供应商费用 0 元。
