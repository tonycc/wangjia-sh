# AI-RENDER-CLEANUP-001 PBR/Blender/Shadow 代码库清理实施计划

- 日期：2026-07-24
- 状态：已完成（2026-07-24）
- 上级实施计划：[AI 装修渲染平台 MVP 实施计划](2026-05-02-ai-interior-platform-mvp-implementation-plan.md)
- 目标设计：[AI 唯一生产渲染链优化设计](../specs/2026-07-24-ai-only-production-rendering-design.md)
- 前置任务：[AI-RENDER-000 工作区基线整理实施计划](2026-07-24-task-ai-render-000-workspace-baseline-implementation-plan.md)
- 可恢复检查点：`codex/pbr-rollout-checkpoint` 的 `c8c1cf2`，禁止整体 merge 或 cherry-pick。

## 1. 任务目标

系统尚未正式上线。基于已确认的单一 AI 生产链，删除 PBR、Blender 与 shadow 的所有当前运行时入口，移除其数据库 schema、配置、管理端/API 契约、部署依赖和测试。新建渲染任务不再选择路由，固定进入现有 AI pipeline。

本任务不实现多图 `ControlBundle`、白模/Semantic/实例图、供应商 Spike、局部修复、Q3 或新模型适配器；这些属于后续任务。本任务也不删除 Liblib、旧 Refiner 或单图 AI 协议，直到 AI-RENDER-001 供应商 Spike 给出替代组合的 GO 结论。

## 2. 范围

### 删除

- `app.domains.rendering.pbr_pipeline`、`pbr_primary`、`pbr_quality`、`routing` 中 PBR 路由和 PBR 运行时；
- `app.integrations.scene_renderer`、Blender driver、renderer spike/盲评脚本、Blender 安装脚本与 PBR 质量验收脚本；
- `app.domains.shadow`、shadow worker 调度、shadow 配置和 shadow 评测 tables；
- `render_pipeline`、`render_strategy`、`pbr_base_pipeline_enabled`、shadow 配置、`pbr_base` 资产变体与 `pbr_render | quality_check` attempt 路径；
- 管理端 AI/PBR 切换、PBR 能力展示、PBR 环境变量、OpenAPI/API client 对应字段；
- PBR/Blender/shadow 专属单元、集成与脚本测试。

### 保留

- 当前 AI 主调用、任务状态机、租约、幂等、配额、selected 资产展示；
- `SceneSpecSnapshot`、通用 SceneCompiler、`semantic_map.py`、`perspective.py`、家具布局和通用资产能力；
- `RenderAttempt`、`RenderAsset` 和当前 AI 历史语义，待后续任务再迁移为 `generation | repair | quality_vlm` 与新候选变体；
- `codex/pbr-rollout-checkpoint` 分支及其提交，作为只读恢复来源。

## 3. 实施步骤

- [x] 盘点并删除 PBR/Blender/shadow 运行时代码、脚本、测试和部署说明；保留软光栅器及 AI 主链。
- [x] 将创建任务与 Worker 固定到 AI，移除 `render_pipeline`、`render_strategy` 和 PBR/shadow runtime config。
- [x] 删除 PBR/shadow 专属 ORM model、关系、枚举约定和当前 schema；新增一次性 Alembic migration 从现有 head 删除表、列、索引和外键。
- [x] 删除 PBR 管理端/API schema，导出 OpenAPI 并重新生成 `packages/api-client`；同步小程序与管理端调用。
- [x] 清理 PBR/Blender/shadow 测试、fixture、脚本与运行手册；补充单一 AI 路由、迁移和无 PBR 配置回归。
- [x] 在全新本地开发数据库运行 migration，执行受影响测试、ruff、OpenAPI 漂移、管理端/小程序 typecheck 和 `git diff --check`。
- [x] 更新本计划、上级计划、规格索引和清理报告；确认 WIP 检查点未合并。

## 4. 数据库策略

- 本任务不压缩或删除已归档的 Alembic 历史文件，避免破坏已有开发环境的 revision 链。
- 新 migration 以当前 head 为 `down_revision`，删除 `shadow_evaluation_runs`、`shadow_evaluation_cases`、PBR 专属 material/binding 结构及 `render_jobs.render_strategy` 等当前 schema；具体表/列须以 model 引用盘点为准。
- 因系统未上线，migration 为前向清理：不提供 downgrade。若需恢复旧 schema，切回检查点代码并重建开发数据库；检查点只保护代码，不保护已删除数据。
- 现有 `RenderAsset.variant` 与 `RenderAttempt.attempt_type` 只删除 PBR 路径，不在本任务提前引入 `ai_primary`、`ai_repaired` 或 `repair`。

## 5. 验证方式

- `rg` 验证 `apps/api/app`、`apps/admin-web/src`、`apps/wechat-miniapp/miniprogram` 与当前 API client 中没有可执行 PBR/Blender/shadow 装配；历史 docs、历史 migration 和检查点分支不纳入该断言。
- `cd apps/api && uv run alembic upgrade head` 在全新开发数据库通过。
- `cd apps/api && uv run pytest`、`cd apps/api && uv run ruff check .` 通过。
- 导出 OpenAPI、重新生成 API client，运行 `npm run check:openapi-drift`、`npm run typecheck:admin`、`npm run typecheck:wechat` 与 API client typecheck。
- 手动验证：管理端不显示链路选择；新任务固定 AI；本地部署不需要 Blender。

## 6. 风险与边界

- 删除当前 schema 是破坏性操作，仅针对未上线开发环境；检查点保护代码，不保护数据库记录。
- `pbr_quality.py` 中可复用的碰撞、遮挡和 protect 规则不得直接保留在 PBR 模块；后续 AI-RENDER-002/004 重新实现。
- `CompiledSceneArtifact`、SceneCompiler preview 与 DesignAsset 是否仍被控制图链消费，必须逐项核对，不能因名称含 PBR 而误删。
- Liblib 和旧 Refiner 暂时仍在 AI 基线中，直到供应商 Spike 通过；本任务不扩大到模型替换。

## 7. 执行与验证记录

- 新增迁移 `260724_ai_render_cleanup`，从 `260724_rollout_001` 删除 PBR material/binding、shadow 评测表、`render_jobs.render_strategy` 与 `render_attempts.compiled_scene_artifact_id`。
- 已在现有本地开发数据库升级并检查最终 schema；另创建隔离临时数据库，从首个 Alembic revision 完整升级至 head，检查通过后立即删除。
- 后端验证：`uv run pytest`（1094 项）、`uv run pytest tests/workers -q`（54 项）、`uv run ruff check app tests --output-format=concise` 均通过。
- 契约与前端验证：重新导出 OpenAPI、重新生成 API client，`check:openapi-drift`、API client、管理端和小程序 typecheck 均通过。
- `codex/pbr-rollout-checkpoint` 的 `c8c1cf2` 保持未合并，仅作为只读恢复来源。
- 清理结果见[AI-RENDER-CLEANUP-001 清理报告](2026-07-24-task-ai-render-cleanup-001-cleanup-report.md)。
