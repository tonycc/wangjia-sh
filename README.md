# AI 装修渲染平台

本仓库用于构建微信小程序、Vue 管理端和 FastAPI 后端组成的 AI 装修渲染平台 MVP。当前阶段以模拟酷家乐和模拟 AI 渲染适配器跑通产品闭环。

## 文档入口

- [本地开发运行手册](docs/runbooks/local-development.md)
- [MVP 演示脚本](docs/runbooks/mvp-demo-script.md)
- [MVP 验收指导文档](docs/runbooks/mvp-acceptance-guide.md)
- [OpenAPI 与 API Client 说明](docs/api/openapi-notes.md)
- [MVP 主实施计划](docs/superpowers/plans/2026-05-02-ai-interior-platform-mvp-implementation-plan.md)

## 目录结构

```text
apps/
  api/              FastAPI 后端服务
  admin-web/        Vue 3 管理端
  wechat-miniapp/   微信原生小程序
infra/docker/       本地开发依赖服务
docs/               产品、架构、计划和原型文档
```

## 本地开发

启动本地依赖服务：

```sh
docker compose -f infra/docker/docker-compose.local.yml up -d
```

运行后端测试：

```sh
cd apps/api
uv run pytest tests
uv run ruff check app tests
```

启动 API：

```sh
cd apps/api
uv run uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

启动管理端开发服务：

```sh
npm run dev:admin
```

微信小程序开发请用微信开发者工具打开 `apps/wechat-miniapp`。

## 项目进度

当前 MVP 进度以 [MVP 主实施计划](docs/superpowers/plans/2026-05-02-ai-interior-platform-mvp-implementation-plan.md) 为准。

常用验证：

```sh
cd apps/api && uv run pytest tests && uv run ruff check app tests
npm --workspace apps/admin-web run typecheck
npm --workspace apps/wechat-miniapp run typecheck
git diff --check
```

## 执行约束

开发任务必须遵循 `AGENTS.md` 和 `docs/superpowers/plans/2026-05-02-ai-interior-platform-mvp-implementation-plan.md`，按实施计划逐个任务推进，并在验证后更新任务状态。
