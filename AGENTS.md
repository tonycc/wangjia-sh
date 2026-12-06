# AGENTS.md

- 租户接口必须校验 `subject_scope == "tenant"`、`tenant_id` 隔离与权限码（跨租户资源返回 404）。
- 破坏性 API/DB 变更须说明兼容与迁移策略；禁止手改 `packages/api-client/src/generated/*`，统一由后端 schema 导出并生成。
- 管理端无权限写操作不渲染，高风险操作经 `ElMessageBox.confirm` 二次确认，样式复用 `src/styles.css` 全局类与 Token。
- 中文回复与文档；交付走功能分支 → PR → CI 绿灯后合并。
- Workflow 与子任务默认使用 `workspace="inherit"` 复用当前工作树，避免复制 worktree；确需隔离并行写入时，任务结束后立即清理临时 worktree 与分支。

常用检查：
```sh
cd apps/api && uv run pytest && uv run ruff check app tests
cd apps/api && uv run python scripts/export_openapi.py
npm --workspace packages/api-client run generate && npm run check:openapi-drift
npm run typecheck:admin && npm run lint:admin && npm --workspace apps/admin-web run validate:ui && npm --workspace apps/admin-web run test
npm run check:ai-render-retired-paths && npm run check:repo-policy && python3 scripts/check_attempt_fencing.py
```
