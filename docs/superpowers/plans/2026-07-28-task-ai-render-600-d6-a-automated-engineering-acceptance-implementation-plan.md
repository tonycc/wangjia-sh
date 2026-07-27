# AI-RENDER-600 D6-A：自动化工程验收实施计划

状态: 已完成

任务编号：AI-RENDER-600 D6-A

上位计划：[AI-RENDER-600 阶段 D AI 唯一在线链切换实施计划](2026-07-27-task-ai-render-600-ai-only-online-cutover-implementation-plan.md)

前置任务：[AI-RENDER-500 C9-R1 Q3 离线保守回放实施计划](2026-07-27-task-ai-render-500-c9-r1-offline-q3-conservative-replay-implementation-plan.md)

## 1. 目标与边界

完成 AI 唯一在线链进入专用内部租户真实演练前的自动化工程验收，证明 generation A、
repair B、regeneration A2、备用模型、唯一 selected、稳定失败、租约/fencing、配额冲正、
通知幂等以及管理端/小程序流程均可重复验证。

本任务不调用真实图片供应商、不生成新装修图片、不运行 holdout、不修改配额或通知业务
规则，不启用普通租户 `execute`，也不产生阶段 C `GO`。D6-A 通过后只进入 D6-B 配置冻结
和专用内部租户小批量演练。

## 2. 审计结论

- [x] generation A、repair B、regeneration A2、Q3 UNKNOWN、保护区漂移和唯一 selected
  已有分层自动化测试。
- [x] write-ahead attempt、供应商重入、对象存储失败、租约、claim token、fencing、配额
  扣减/冲正、通知恰好一次和小程序成功/失败/重新生成已有回归基础。
- [x] 当前缺少 candidate-first 备用模型分支的直接回归。
- [x] 当前 `projected_cost_fen` 在 pipeline 中固定为 0，恢复预算未按冻结价格真实执行。
- [x] 当前恢复 `deadline_seconds` 只被冻结和校验，付费 repair/regeneration 前未执行。
- [x] 数据库基础设施异常已有 worker fail-loud 回归；事务写入失败已有资产/outbox 原子回滚
  回归，本任务不引入吞掉数据库异常的兼容路径。

## 3. 涉及文件或模块

- `apps/api/app/domains/rendering/recovery_budget.py`
- `apps/api/app/domains/rendering/recovery_planner.py`
- `apps/api/app/domains/rendering/candidate_orchestrator.py`
- `apps/api/app/domains/rendering/candidate_first_execute.py`
- `apps/api/app/domains/rendering/pipeline.py`
- `apps/api/app/domains/rendering/error_codes.py`
- `apps/api/tests/domains/rendering/`
- `apps/api/tests/workers/`
- `docs/runbooks/ai-render-d6a-automated-acceptance.md`
- 上位阶段计划、MVP 主计划、清理清单、规格索引和 `docs/project-progress.md`

## 4. 实施步骤

- [x] 审计 D6-A 验收项与现有自动化覆盖，记录真实缺口。
- [x] 创建任务级实施计划并挂接上位 D6-A。
- [x] 实现冻结模型单次调用价格到分的 fail-closed 解析。
- [x] 按 repair、主模型 regeneration、备用模型分别传递动作成本，不再固定传 0。
- [x] 在首次恢复决策和 repair 后追加 regeneration 前检查累计预算。
- [x] 从初次 generation attempt 起计算恢复 deadline，并在每次付费恢复前复查。
- [x] 为 deadline 使用稳定错误码，保持小程序现有 deadline 分类兼容。
- [x] 补齐备用模型、动作成本、累计预算、deadline 和禁止额外付费调用回归。
- [x] 运行 candidate-first、质量、worker、配额、通知、API、管理端和小程序验收集。
- [x] 形成 D6-A 自动化验收矩阵，记录命令、数量和未覆盖的 D6-B 真实依赖项。
- [x] 同步上位计划、MVP 主计划、清理清单、规格索引和项目进度。
- [x] 提交本任务独立变更。

## 5. 验证方式

```sh
cd apps/api
uv run pytest \
  tests/domains/rendering/test_recovery_budget.py \
  tests/domains/rendering/test_recovery_planner.py \
  tests/domains/rendering/test_candidate_orchestrator.py \
  tests/domains/rendering/test_candidate_first_execute.py \
  tests/domains/rendering/test_execute_closed_loop.py
uv run pytest \
  tests/workers/test_render_pipeline.py \
  tests/workers/test_worker_frozen_config.py \
  tests/workers/test_quality_tasks.py \
  tests/domains/test_quota_service.py \
  tests/domains/test_outbox_dispatcher.py \
  tests/api/test_render_job_routes.py
uv run ruff check .
cd ../..
npm --workspace apps/admin-web run test
npm run typecheck:admin
npm run lint:admin
npm --workspace apps/admin-web run validate:ui
npm --workspace apps/wechat-miniapp run test
npm run typecheck:wechat
npm run lint:wechat
npm --workspace apps/wechat-miniapp run validate:project
npm --workspace apps/wechat-miniapp run validate:ui
npm run check:openapi-drift
npm run check:ai-render-retired-paths
git diff --check
```

根据定向结果和变更风险，再决定是否补跑后端全量 `uv run pytest`；未执行项必须在验收记录
中如实说明。

## 6. 上下游影响

- 上游继续使用冻结 `RecoveryPolicyV1` 和模型价格快照，不改变价格来源、单位或运营配置。
- 恢复预算只约束初次 generation A 之后的付费恢复动作；初次用户请求计费口径不变。
- deadline 从初次 generation attempt 开始计时，过期后不再发起新的 repair、A2 或备用
  模型调用，已有候选按现有保守规则稳定失败。
- 下游 D6-B 仍需冻结专用租户、内部账号、任务数、成本上限、deadline、人工确认和
  `execute -> plan_only -> off` 回退参数。
- 正式 calibration、holdout、扩大灰度和真实用户自动交付继续由阶段 C `GO` 阻塞。

## 7. 完成条件

1. 每个付费恢复动作在调用前同时通过动作级预算和 deadline 检查。
2. repair 后追加 regeneration 使用剩余预算，不能越过总成本上限。
3. 预算或 deadline 阻断后不新增付费 attempt/call，场景稳定失败且错误码可分类。
4. A/B/A2/backup、唯一 selected、质量失败、事务失败、租约/fencing、配额和通知均有
   自动化证据。
5. 后端、管理端、小程序和静态门禁通过，验收矩阵与进度文档同步到下一项 D6-B。
