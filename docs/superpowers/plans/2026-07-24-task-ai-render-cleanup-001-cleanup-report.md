# AI-RENDER-CLEANUP-001 清理报告

- 日期：2026-07-24
- 状态：已完成
- 对应计划：[PBR/Blender/Shadow 代码库清理实施计划](2026-07-24-task-ai-render-cleanup-001-pbr-blender-shadow-cleanup-implementation-plan.md)

## 清理结果

- 删除 PBR 路由、PBR pipeline、Blender scene renderer、shadow 评测、Celery 队列与定时任务、运营开关、部署脚本、renderer spike、fixture 和专属测试。
- 新建任务不再保存 `render_strategy`，worker 固定调用现有 AI pipeline；AI 终局失败直接失败，不会进入 PBR 回退。
- 删除 PBR material/binding 与 shadow 表；新迁移 `260724_ai_render_cleanup` 同时移除 `render_jobs.render_strategy` 和 `render_attempts.compiled_scene_artifact_id`。
- 管理端、OpenAPI、生成 API client 和小程序不再暴露链路选择或 shadow 预览审计。通用 `CompiledSceneArtifact`、SceneCompiler preview、软光栅器、SceneSpec、家具布局和 AI 主链保留。

## 恢复边界

- 迁移是前向删除，不提供 downgrade；需要恢复旧代码时以 `codex/pbr-rollout-checkpoint` 的 `c8c1cf2` 为只读来源，并重建开发数据库。
- 检查点未合并，且不应整体 merge 或 cherry-pick。
- Liblib、旧 Refiner 和单图 AI 协议不是本次删除范围，等待供应商能力 Spike 的 GO 结论后再一次性清理。

## 验证记录

- 现有本地开发数据库已升级到 `260724_ai_render_cleanup`，并确认已删表和字段不存在。
- 隔离临时数据库从首个 Alembic revision 完整升级到 head，schema 校验后已删除。
- `uv run pytest`（1094 项）、`uv run pytest tests/workers -q`（54 项）、`uv run ruff check app tests --output-format=concise` 通过。
- OpenAPI 导出和 API client 重新生成完成；OpenAPI 漂移检查、API client、管理端与小程序 typecheck 通过。
