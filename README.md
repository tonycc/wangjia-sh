# AI 装修渲染平台

本仓库用于构建由微信小程序、Vue 管理端和 FastAPI 后端组成的 AI 装修渲染平台。项目已在 MVP 基础上完成供应链能力扩展 Phase 0–1（原 Phase 2 报价域已被智能算量 v2 干净切换取代），并将渲染链收口为单一 AI 生产链。当前能力包括微信登录、手机号授权、渲染队列、多图 AI 渲染、质量评测与候选恢复、对象存储、管理端认证、材料库管理、智能算量与导出。完整现状以 [项目当前进度](docs/index/project-progress.md) 为准。

## 文档入口

- [项目当前进度](docs/index/project-progress.md) —— 以代码仓库当前 `main` 实际落地为准的权威现状文档
- [本地开发runbooks](docs/development/runbooks/local-development.md)
- [Web 管理端产品方案](docs/history/legacy-prototypes/admin-web-product-solution.md)（MVP 阶段历史方案，当前以规格索引为准）
- 微信小程序高保真 UI 基准：已迁移至小程序独立仓库 `wangjia-sh-app` 的 `docs/design/final-ui/`，本仓库不再保留副本
- [OpenAPI 与 API Client 说明](docs/development/api-integration/openapi-notes.md)
- [微信小程序api-integration文档](docs/development/api-integration/miniapp-integration.md)
- [SU 算量插件api-integration文档](docs/development/api-integration/su-plugin-integration.md)
- [MVP 主plans](docs/design/plans/2026-05-02-ai-interior-platform-mvp-implementation-plan.md)
- [Superpowers specs索引](docs/design/specs/README.md)
- [供应链能力扩展设计文档](docs/design/specs/2026-06-05-supply-chain-extension-design.md)
- [供应链能力扩展 L3 Reference](docs/design/specs/2026-06-05-supply-chain-extension-l3-reference.md)
- [AI 唯一生产渲染链设计](docs/design/specs/2026-07-24-ai-only-production-rendering-design.md)
- [阶段 B AI 渲染质量评测设计](docs/design/specs/2026-07-26-ai-render-stage-b-quality-evaluation-design.md)
- [阶段 C 恢复与候选裁决设计](docs/design/specs/2026-07-26-ai-render-stage-c-retry-local-repair-design.md)
- [运行时替身清单](docs/development/runbooks/runtime-substitutes.md)
- [管理端本地验收清单](docs/development/runbooks/admin-web-local-acceptance-checklist.md)
- 小程序发布检查清单：已迁移至独立仓库 `wangjia-sh-app` 的 `docs/wechat-miniapp-release-checklist.md`，本仓库不再保留副本
- [腾讯云轻量应用服务器生产部署操作手册](docs/release/runbooks/tencent-lighthouse-production-deployment.md)
- [单机 A 方案向托管 B 方案演进](docs/release/runbooks/production-a-to-b-migration.md)

## 目录结构

```text
apps/
  ../development/api-integration/              FastAPI 后端服务
  admin-web/        Vue 3 管理端
packages/
  api-client/       OpenAPI 导出与生成的 TypeScript 类型（发布为 @tonycc/api-client）
  shared-contracts/ 前后端共享契约与漂移检查
infra/docker/       本地开发依赖服务
infra/production/   生产部署包、脚本、Nginx 与 systemd 工件
docs/               产品、架构、计划和原型文档
```

微信小程序源码已迁移至独立仓库
[tonycc/wangjia-sh-app](https://github.com/tonycc/wangjia-sh-app)（WX-REPO-001）。

## 本地开发

首次安装前端依赖：

```sh
npm install
```

一键启动本地 Docker 依赖、MinIO、数据库迁移、API、worker 和管理端：

```sh
npm run start:local
```

微信小程序开发请 clone 独立仓库
[tonycc/wangjia-sh-app](https://github.com/tonycc/wangjia-sh-app) 并用微信开发者工具打开其根目录。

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

常用前端与契约检查：

```sh
npm run typecheck:admin
npm run lint:admin
npm run check:openapi-drift
```

API 契约变更后导出 OpenAPI 并重新生成 API client：

```sh
cd apps/api && uv run python scripts/export_openapi.py
npm --workspace packages/api-client run generate
npm --workspace packages/api-client run typecheck
```

## 供应链扩展进度

Phase 0（IAM/RBAC）、Phase 1（材料库）已完成；原 Phase 2（报价域、SU 推送、BoM 编辑、SKU 映射、Excel/PDF 导出）已被智能算量 v2 干净切换取代，无兼容入口。后续 Phase 3 计划内容见 [设计文档 §9.5](docs/design/specs/2026-06-05-supply-chain-extension-design.md#95-phase-3-待定方向)。

供应链扩展的执行基线为 [设计文档](docs/design/specs/2026-06-05-supply-chain-extension-design.md) 与 [L3 Reference](docs/design/specs/2026-06-05-supply-chain-extension-l3-reference.md)，各阶段任务级计划已随对应阶段落地归档清理。供应链 IAM 采用干净切换策略，不为旧 `admin_users/admin_sessions` 保留兼容桥接。

项目整体现状（AI 渲染忠实度阶梯、布局交互化、管理端等全部范围）以 [项目当前进度](docs/index/project-progress.md) 为准。

常用验证：

```sh
cd apps/api && uv run pytest tests && uv run ruff check app tests
npm --workspace apps/admin-web run typecheck
git diff --check
```

## 执行约束

开发任务必须遵循 [AGENTS.md](AGENTS.md)。中大型任务、里程碑任务或用户明确要求规划时，以对应plans为准逐项推进；小范围功能、样式、文案或缺陷修复可直接实现并验证。
