# SHADOW-001 步骤 4：乱序证据归集与 canonical report 实施计划

- 日期：2026-07-22
- 任务编号：SHADOW-001-S04
- 任务名称：乱序终态归集、两臂证据采集与 canonical report
- 状态：已完成
- 所属任务：[SHADOW-001 新旧链双轨影子评测实施计划](2026-07-22-task-shadow-001-dual-pipeline-evaluation-implementation-plan.md)

## 目标与边界

将步骤 3 的影子 PBR 执行结果和既有正式 AI attempt/asset 按同一 frozen case 安全归集。PBR 与 AI 可以任意先后到达、重复投递；仅在两臂均有终态证据时完成 case。PBR 失败也必须记录稳定终态码与可审计 attempt 证据，不得因先后顺序遗漏任一臂。

本步骤复用已有指标推导与 canonical report 构建/封存能力，补齐真实 worker 数据流、质量报告读取与可重复 reconciliation；不实现管理端/OpenAPI、故障演练、真实 60 case 批次、盲评导入或最终准入决策。

## 涉及文件或模块

- `apps/api/app/domains/shadow/`：两臂 attempt 发现、质量报告验证、幂等证据登记、终态归集与 report 预览。
- `apps/api/app/workers/tasks.py`、`celery_app.py`：影子 PBR 完成后归集，以及周期性补偿扫描以覆盖 AI 晚到。
- `apps/api/tests/domains/shadow/`、`apps/api/tests/workers/`：乱序、重复、成功、质量失败、缺失证据和正式链零副作用测试。

## 开发步骤

- [x] 1. 审核已有 evidence service、PBR attempt/quality report 形状与步骤 3 worker 输出，确定需补齐的实际归集边界。
- [x] 2. 实现确定性 attempt 选择、质量报告内容读取/哈希校验与 PBR 成功/失败证据登记。
- [x] 3. 实现可重复的 case reconciliation：AI/PBR 任意先后到达，证据齐备后才转换 COMPLETE 或 FAILED_SHADOW。
- [x] 4. 接入 shadow worker 完成回调和周期性补偿任务；不得触碰正式任务状态、配额、selected 资产或通知。
- [x] 5. 补齐领域及 worker 测试，覆盖乱序、重复、缺失和失败证据，以及 canonical report 可复算。
- [x] 6. 运行受影响 pytest、ruff 和 `git diff --check`；通过后同步本计划和主计划状态。

## 验证方式

- AI 先到、PBR 先到和重复 reconciliation 得到相同 case 证据与终态。
- PBR 成功要求 render attempt、quality attempt、candidate asset 和可验证质量报告闭合；失败保留稳定 reason 与 attempt 证据。
- 任一臂未终态时 case 不得被提前 COMPLETE/FAILED_SHADOW；缺失值保持 unknown 并进入后续 report 输入。
- 归集和补偿任务不修改正式 `RenderJob`/`RenderScene` 状态、租约、selected 资产、配额或通知。

## 实现与验证记录

- `ShadowEvidenceReconciler` 以 `RenderScene.selected_asset_id` 所属 attempt 为首选 AI 证据；没有 selected 时按终态完成时间、attempt 序号、ID 的固定顺序选取最后一次正式执行，不按图像评分挑选结果。
- 成功 PBR 证据要求 `pbr_render`、`quality_check`、`pbr_base` candidate 和对象存储内的 `PbrQualityReportV1` 闭合；失败路径要求至少一条终态 PBR/QUALITY attempt，并将质量门失败、存储失败或渲染失败写入稳定 reason。
- `process_shadow_pbr_case` 结束后立即归集；`reconcile_shadow_evaluation_cases` 每个 outbox 调度周期扫描 `PBR_RUNNING` case，覆盖 AI 晚到、重复消息和 worker 重启。未持久化权威 attempt 的异常不会伪造失败结论，而是保持待补偿状态。
- 2026-07-22：`cd apps/api && uv run pytest tests/domains/shadow/test_shadow_service.py tests/domains/shadow/test_shadow_orchestrator.py tests/domains/shadow/test_shadow_config.py tests/workers/test_celery_registration.py tests/workers/test_render_pipeline.py -q`，`136 passed`。
- 2026-07-22：受影响文件 `uv run ruff check` 通过；`git diff --check` 通过。

## 上下游影响

- 上游依赖步骤 1–3 的冻结 case、独立 queue 及 PBR candidate/attempt 语义。
- 下游步骤 5 使用 tenant 开关 API；步骤 6 在本归集入口上覆盖故障注入；步骤 7–10 使用本步骤产生的完整 case/report 证据。
