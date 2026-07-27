# AI 渲染 D6-A 自动化工程验收记录

状态: 已完成

执行日期：2026-07-28

任务计划：[AI-RENDER-600 D6-A 自动化工程验收实施计划](../superpowers/plans/2026-07-28-task-ai-render-600-d6-a-automated-engineering-acceptance-implementation-plan.md)

## 1. 验收边界

D6-A 只验证 AI 唯一在线链的自动化工程约束，不调用真实图片供应商，不生成装修图片，
不运行 calibration/holdout，也不启用普通租户 `execute`。本记录通过后只允许进入 D6-B
专用内部租户小批量真实演练，不代表阶段 C `GO` 或公开生产准入。

恢复成本从初次 generation A 之后开始计算。每个 repair、主模型 regeneration 和备用模型
动作均采用“模型单图价格 + 最多两次 quality VLM 调用”的保守上界，并向上取整到分。
`unit_price` 只接受明确的单图 CNY 价格；token 计价、未知币种、非正数和歧义结构均
fail-closed。deadline 从初次 generation attempt 的 `started_at` 起算，并在每个付费动作
调用前复查。

## 2. 自动化证据矩阵

| 验收项 | 自动化证据 | 结论 |
| --- | --- | --- |
| generation A、repair B、regeneration A2、备用模型 | `test_candidate_first_execute.py`、`test_execute_closed_loop.py` | 主候选、局部修复、全局重生成和备用模型分支均有直接回归 |
| 动作成本与累计预算 | `test_recovery_budget.py`、`test_recovery_planner.py`、`test_pipeline_recovery_budget.py` | 冻结价格按动作接入 pipeline；repair 后 A2 使用剩余预算 |
| deadline 与禁止额外付费调用 | `test_recovery_budget.py`、`test_candidate_first_execute.py` | 初次 generation 起算；决策后、供应商调用前二次检查；阻断后调用计数为 0 |
| Q3 UNKNOWN、保护区漂移、唯一 selected | `test_candidate_orchestrator.py`、`test_candidate_first_execute.py`、`test_edit_comparison.py`、`test_render_attempt.py` | UNKNOWN fail-closed；漂移硬闸；候选只能产生一个 selected |
| write-ahead、供应商重入、对象存储和事务失败 | `test_render_pipeline.py`、`test_quality_tasks.py`、`test_pipeline_quality_provenance.py` | provider request 可恢复且不重复提交；存储/事务异常稳定失败或原子回滚 |
| 租约、claim token、fencing、幂等 | `test_render_pipeline.py`、`test_worker_frozen_config.py`、`test_render_job_routes.py` | 重领任务不能覆盖新 owner；重复请求与重复投递不产生重复业务动作 |
| 配额扣减与冲正 | `test_quota_service.py`、`test_render_job_routes.py` | 扣减、超限、幂等、系统失败冲正和用户失败不冲正均有覆盖 |
| 通知恰好一次与 outbox | `test_render_pipeline.py`、`test_outbox_dispatcher.py`、`test_quality_tasks.py` | 重复投递不重复通知；outbox 支持锁、重试、回收和终态 |
| 管理端与小程序流程 | 管理端 22 文件/75 测试；小程序 1 文件/13 测试；两端 typecheck、lint、UI 门禁 | 配置管理及创建、轮询、成功、稳定失败、重新生成的前端策略通过 |
| 契约与旧链退出 | OpenAPI drift、AI render retired-path scan | 契约无漂移；运行代码未重新引入旧渲染链 |

## 3. 执行结果

后端定向验收：

```text
67 passed, 4 warnings
```

后端 worker、质量、配额、通知和 API 扩展集：

```text
145 passed, 45 warnings
```

后端全量回归：

```text
2009 passed, 187 warnings
```

管理端、小程序与静态门禁：

```text
admin-web: 22 test files / 75 tests passed
wechat-miniapp: 1 test file / 13 tests passed
admin-web typecheck/lint/validate:ui passed
wechat-miniapp typecheck/lint/validate:project/validate:ui passed
OpenAPI drift check passed
AI render retired-path scan passed
Ruff check passed
```

当前 Node `v26.5.0` 在未指定持久化文件时暴露不可用的全局 `localStorage`，管理端测试首次
运行因此有 4 条存储用例环境失败。使用以下参数复跑后 75/75 通过，未修改管理端业务代码：

```sh
NODE_OPTIONS=--localstorage-file=/tmp/wangjia-admin-vitest-localstorage.json \
  npm --workspace apps/admin-web run test
```

Pillow `Image.getdata`、既有 HTTP 422 弃用提示和测试短 JWT 密钥告警不影响本次结论；
最终没有测试失败。

## 4. D6-B 仍需真实验证

- 冻结专用内部租户、内部账号、每批任务数、动作次数、成本上限和 deadline。
- 使用真实主模型、repair 模型、可选备用模型、quality VLM、对象存储、Redis 和 worker
  执行小批量 `execute`。
- 每个输出人工确认实际 selected、失败码、调用次数、成本、时延和 provenance。
- 演练 `execute -> plan_only -> off`，确认停止新的付费恢复且不进入任何旧链。
- 发生错误 selected、重复付费、越权、隐私泄漏、重复通知或无法回退时立即停止。

## 5. 当前结论

D6-A 自动化工程验收通过，可以进入 D6-B 配置冻结与专用内部租户真实演练准备。该结论
不是阶段 C `GO`；普通租户、真实用户自动交付、扩大灰度和正式 holdout 继续阻塞。
