# Task 10 本地验收与生产准备实施计划

**任务编号:** Task 10

**任务名称:** 本地验收与生产准备

**状态:** 已完成

## 1. 目标

补齐管理端本地验收所需的本地启动环境说明、发布前验收清单和阶段性进度记录，让管理端进入生产发布准备前可以按文档逐项检查。

## 2. 涉及文件或模块

- Modify: `docs/runbooks/local-development.md`
- Create: `docs/runbooks/admin-web-local-acceptance-checklist.md`
- Modify: `docs/project-progress.md`
- Modify: `docs/superpowers/plans/260523-task-web-admin-overall-implementation-plan.md`
- Modify: `docs/superpowers/plans/260525-task-10-local-acceptance-production-readiness-implementation-plan.md`

## 3. 开发步骤

- [x] **Step 10.1: 更新本地开发环境说明**

  在 `docs/runbooks/local-development.md` 补充管理端本地验收和生产配置相关环境变量：

  - `AI_INTERIOR_DATABASE_URL`
  - `AI_INTERIOR_ADMIN_API_TOKEN`
  - `AI_INTERIOR_ADMIN_LOCAL_USERNAME`
  - `AI_INTERIOR_ADMIN_LOCAL_PASSWORD`
  - `AI_INTERIOR_OBJECT_STORAGE_*`
  - `AI_INTERIOR_KUJIALE_MODE`
  - `AI_INTERIOR_AI_RENDERER_MODE`
  - `AI_INTERIOR_OPENAI_*`
  - `VITE_API_PROXY_TARGET`
  - `VITE_ADMIN_API_TOKEN`

  文档必须说明 mock 模式不需要真实外部密钥，真实供应商联调必须只通过本地 `.env` 或配置中心录入密钥，不提交到仓库。

- [x] **Step 10.2: 新增管理端本地验收清单**

  创建 `docs/runbooks/admin-web-local-acceptance-checklist.md`，覆盖：

  - 登录与权限。
  - Dashboard。
  - 渲染任务列表与详情。
  - 线索列表与详情。
  - 用户列表与详情。
  - 风格模板。
  - 配置中心：免费额度、渲染策略、运营开关、AI 供应商、酷家乐接入。
  - 审计记录。
  - 与小程序 mock 主链路的闭环检查。
  - 发布前自动验证命令。

- [x] **Step 10.3: 更新项目阶段性进度**

  在 `docs/project-progress.md` 中增加 Web 管理端当前阶段进展，明确：

  - Task 0 到 Task 10 已按 Web 管理端实施计划完成。
  - 管理端已具备本地验收入口。
  - 本地验收清单路径。
  - 下一步进入人工本地验收和 PR/发布整理。

- [x] **Step 10.4: 文档自检**

  手动检查新增和修改文档：

  - 标题层级清晰。
  - 相对链接正确。
  - 不包含真实密钥、手机号或敏感信息。
  - 命令可从仓库根目录或指定目录执行。

- [x] **Step 10.5: 全量验证**

  按主计划运行：

  ```sh
  cd apps/api
  uv run pytest
  uv run ruff check .
  cd ../..
  npm run check:openapi-drift
  cd apps/admin-web
  npm run validate:ui
  npm run typecheck
  npm run lint
  npm run build
  git diff --check
  ```

- [x] **Step 10.6: 更新计划状态并提交任务改动**

  验证通过后更新：

  - 主实施计划 Task 10 状态和步骤。
  - 本任务级计划状态和步骤。

  提交信息建议：

  ```sh
  git commit -m "Add admin local acceptance docs"
  ```

## 4. 验证方式

- 手动检查 `docs/runbooks/local-development.md`。
- 手动检查 `docs/runbooks/admin-web-local-acceptance-checklist.md`。
- 手动检查 `docs/project-progress.md`。
- `cd apps/api && uv run pytest`
- `cd apps/api && uv run ruff check .`
- `npm run check:openapi-drift`
- `cd apps/admin-web && npm run validate:ui`
- `cd apps/admin-web && npm run typecheck`
- `cd apps/admin-web && npm run lint`
- `cd apps/admin-web && npm run build`
- `git diff --check`

## 5. 可能影响的上下游模块

- 本任务只更新本地验收与生产准备文档，不改后端、管理端或小程序运行时代码。
- 后续人工本地验收可直接按新增清单执行。
- 如果联调发现环境变量或验收项缺失，应优先补充 runbook，不直接扩大产品功能范围。
