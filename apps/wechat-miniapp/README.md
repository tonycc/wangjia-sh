# wangjia-sh-app

AI 装修渲染平台 C 端微信小程序仓库。本仓库与平台仓库 `wangjia-sh` 分离，
独立管理源码权限、分支保护、发布凭据与发布节奏。

> 迁移状态（WX-REPO-001）：本仓库当前为**迁移候选**，唯一源码权威仍是平台仓库
> `wangjia-sh` 的 `apps/wechat-miniapp/`；在权威切换公告（迁移任务 6）发布前，
> 所有小程序改动仍提交到平台仓库，请勿向本仓库直接写入。

## 仓库结构

- `miniprogram/`：小程序源码（页面、组件、服务、资源）。
- `tests/`：Vitest 单元测试。
- `scripts/`：项目配置校验、UI 契约校验、AI 旧路径静态扫描等。
- `docs/`：发布手册、本地开发说明与 UI 设计基线。
- `project.config.json`：微信开发者工具项目配置（可提交）。
- `project.private.config.json`：本地私有配置（不提交）。

## 快速开始

```sh
export CONTRACT_PACKAGE_READ_TOKEN='YOUR_READ_PACKAGES_TOKEN'
npm ci
npm run typecheck && npm run lint && npm test && npm run check:ai-render-retired-paths
```

详见 [本地开发说明](docs/local-development.md) 与
[发布检查手册](docs/wechat-miniapp-release-checklist.md)。

## 关键约定

- API 契约类型来自 GitHub Packages 的 `@tonycc/api-client`，固定精确版本，
  仅 `import type` 使用；升级契约版本即修改 `package.json` 并全量验证。
- 小程序通过 `miniprogram/config/env.ts` 的 API 地址访问平台后端，
  不依赖平台仓库源码。
- 分支与发布治理目标（迁移任务 5/6 完成后生效）：`main` 为受保护分支，CI 全绿
  才能合并；发布 tag（`v*`）仅发布管理员创建。
- 任何密钥、上传私钥、AppSecret 不得提交；Secret 仅在受保护 CI 环境或
  发布管理员本机持有。
