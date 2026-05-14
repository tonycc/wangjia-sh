# 任务 15 端到端 Demo 与文档实施计划

> **给 agentic workers 的要求:** 必需子技能: 使用 `superpowers:executing-plans` 按步骤执行本计划。所有步骤使用复选框（`- [ ]`）语法追踪进度。

**目标:** 补齐 MVP 本地运行、演示路径和 OpenAPI 使用说明，让后续开发或评审可以按文档复现模拟闭环。

**架构:** 文档分为本地开发运行手册、MVP 演示脚本和 OpenAPI 说明。README 只保留入口和高频命令，详细步骤链接到 `docs/runbooks/` 与 `docs/api/`。

**技术栈:** Markdown、FastAPI、uv、npm workspaces、Docker Compose、微信开发者工具。

---

## 影响范围

- 新增: `docs/runbooks/local-development.md`
- 新增: `docs/runbooks/mvp-demo-script.md`
- 新增: `docs/api/openapi-notes.md`
- 修改: `README.md`
- 修改: `docs/superpowers/plans/2026-05-02-ai-interior-platform-mvp-implementation-plan.md`

## 上下游影响

- 不修改应用代码和 API 契约。
- 文档会说明当前 MVP 的模拟适配器边界，以及本地 API 创建渲染任务默认使用 Noop 队列时的手动 pipeline 触发方式。
- 后续真实酷家乐、真实 AI 渲染和生产部署文档应基于这些 runbook 拆分。

## 执行步骤

- [x] **步骤 1: 编写本地开发运行手册**

新增 `docs/runbooks/local-development.md`，包含启动 Docker 服务、运行 API 测试、启动 API、启动 Celery worker、启动管理端、打开小程序开发工具、常见问题和验证命令。

- [x] **步骤 2: 编写 MVP 演示脚本**

新增 `docs/runbooks/mvp-demo-script.md`，按模拟登录、绑定手机号、搜索户型、选择风格、创建渲染任务、等待模拟结果、提交线索、管理端查看线索的顺序描述演示步骤，并提供必要的本地 pipeline 触发补充步骤。

- [x] **步骤 3: 编写 OpenAPI 说明**

新增 `docs/api/openapi-notes.md`，说明 OpenAPI 来源、导出命令、api-client 生成命令、禁止手工修改生成产物、接口变更检查清单和当前 MVP 重点接口。

- [x] **步骤 4: 更新 README 入口**

修改 `README.md`，链接本地运行手册、演示脚本、OpenAPI 说明和主实施计划，并更新常用验证命令。

- [x] **步骤 5: 执行验证并更新主计划状态**

运行:

```sh
uv run pytest tests
npm --workspace apps/admin-web run typecheck
npm --workspace apps/wechat-miniapp run typecheck
git diff --check
```

验证通过后，将主实施计划任务 15 状态改为 `已完成`，勾选主任务步骤 1-3，并同步勾选本任务级计划已完成步骤。若验证失败，记录失败命令和原因，不更新为完成。

验证结果:

- `uv run pytest tests`: 105 passed
- `npm --workspace apps/admin-web run typecheck`: 通过
- `npm --workspace apps/wechat-miniapp run typecheck`: 通过
- `git diff --check`: 通过
