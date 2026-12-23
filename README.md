# AI 装修渲染平台

本仓库包含 FastAPI 后端（`apps/api`）、Vue 3 管理端（`apps/admin-web`）、C 端户型编辑网站（`apps/plan-web`）、OpenAPI 契约包（`packages/api-client`）、共享契约校验（`packages/shared-contracts`）、户型布局内核（`packages/plan-editor`）与户型编辑器组件（`packages/plan-editor-vue`）。微信小程序源码位于独立仓库 `tonycc/wangjia-sh-app`。

## 入口
- [开发约束](AGENTS.md)
- [本地开发](docs/development/runbooks/local-development.md)
- [微信小程序对接](docs/development/api-integration/miniapp-integration.md)
- [SU 算量插件对接](docs/development/api-integration/su-plugin-integration.md)
- [生产部署手册](docs/release/runbooks/tencent-lighthouse-production-deployment.md)
