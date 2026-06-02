# AI 装修渲染平台

本仓库用于构建微信小程序、Vue 管理端和 FastAPI 后端组成的 AI 装修渲染平台 MVP。当前阶段只保留酷家乐临时样本数据；微信登录、手机号授权、渲染队列、AI 渲染、对象存储和管理端认证均按真实依赖路径运行。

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

首次安装前端依赖：

```sh
npm install
```

一键启动本地 Docker 依赖、MinIO、数据库迁移、API、worker 和管理端：

```sh
npm run start:local
```

微信小程序开发请用微信开发者工具打开 `apps/wechat-miniapp`。

只检查启动脚本环境，不启动服务：

```sh
npm run start:local -- --check
```

运行后端测试：

```sh
cd apps/api
uv run pytest tests
uv run ruff check app tests
```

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

开发任务必须遵循 `AGENTS.md`。中大型任务、里程碑任务或用户明确要求规划时，以 [MVP 主实施计划](docs/superpowers/plans/2026-05-02-ai-interior-platform-mvp-implementation-plan.md) 为准逐项推进；小范围功能、样式、文案或缺陷修复可直接实现并验证。
