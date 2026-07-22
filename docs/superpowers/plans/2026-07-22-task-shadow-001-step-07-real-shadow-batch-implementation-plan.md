# SHADOW-001 步骤 7：上线前单租户回归烟测计划

- 日期：2026-07-22
- 任务编号：SHADOW-001-S07
- 任务名称：上线前单租户回归烟测
- 状态：未开始（下一项）
- 所属任务：[SHADOW-001 新旧链双轨影子评测实施计划](2026-07-22-task-shadow-001-dual-pipeline-evaluation-implementation-plan.md)

## 目标与边界

系统尚未正式上线且仅有默认租户。本步骤不进行统计型双轨评测，而是在测试环境保持 PBR/shadow 两项 feature flag 关闭，通过微信开发者工具完成一个客厅、一个卧室的正式 AI 渲染，证明新增的默认关闭能力不改变现有主链。

不得开启 PBR/shadow、不得启动 `shadow-pbr` worker、不得创建 shadow run/case 或 PBR candidate；不得以 fixture、空 run、自动评分或伪造报告代替真实主链结果。本步骤不产生 `GO`、`EXTEND` 或 `NO_GO` 结论，也不解锁 ROLLOUT-001。

## 涉及文件或模块

- 测试环境：API、正式 AI worker、Redis、对象存储和微信开发者工具。
- `apps/api/app/domains/shadow/`：只验证 feature flag 默认关闭时不创建影子数据。
- 本计划及其上层计划：记录 smoke 结果；不生成评测结果文件。

## 开发步骤

- [ ] 1. 部署已提交的测试镜像并执行 migration；确认默认租户的 `pbr_base_pipeline_enabled=false`、`shadow_dual_pipeline_enabled=false`。
- [ ] 2. 在微信开发者工具分别完成一个客厅和一个卧室的正常正式 AI 渲染，记录 job/scene ID 和用户可见结果。
- [ ] 3. 对账两次流程的额度、selected 资产、正式任务状态和通知；确认未创建 shadow run/case、未创建 `pbr_base` candidate，且无 `shadow-pbr` 消费。
- [ ] 4. 保持两项 flag 关闭，记录结果并同步上层计划。

## 验证方式

- 客厅、卧室的正式 AI 流程均成功并向用户正常展示 selected 结果。
- 两次流程的任务状态、额度扣减和通知与当前基线一致。
- `shadow_evaluation_runs`、`shadow_evaluation_cases` 未新增记录，且没有 `pbr_base` candidate。
- 两项 flag 在烟测前后均为关闭；不存在 `shadow-pbr` worker 或 Blender 进程。

## 历史环境核验记录（2026-07-22，只读）

- 当前 PostgreSQL：已绑定 immutable snapshot、`RenderScene.status=SUCCEEDED` 的场景按 room type 统计为空；客厅、卧室均为 **0**，不满足 60 个同源样本及每类至少 30 个的最低条件。`shadow_evaluation_runs=0`、`shadow_evaluation_cases=0`。
- 当前配置：`pbr_base_pipeline_enabled=false`、`shadow_dual_pipeline_enabled=false`；renderer mode 为 `blender`，但当前 worktree 未配置 Blender executable path。
- 当前进程：未发现可用于本 worktree 的独立 `shadow-pbr` Celery worker；只发现另一 worktree 的 Blender 进程，不能混用或接管。

## 已移出本次范围的历史条件

如日后恢复统计型影子评测，须重新建立一份独立计划，并至少满足 60 个真实同源场景、独立 `shadow-pbr` Blender worker、冻结配置、原始证据和人工盲评/准入规则等当时批准的条件。本次不复用这些条件或历史环境结论。

## 上下游影响

- 上游依赖步骤 1–6 已完成的默认关闭安全边界。
- 本次完成后不解锁任何 PBR 灰度、增强或旧链退役任务。
