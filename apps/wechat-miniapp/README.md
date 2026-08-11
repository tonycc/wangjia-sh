# wangjia-sh-app

> **已冻结（2026-08-11，WX-REPO-001 任务 6）**：小程序源码权威已切换到独立仓库
> [`tonycc/wangjia-sh-app`](https://github.com/tonycc/wangjia-sh-app)。本目录只读，
> 不再接受任何改动，并将在迁移收尾（任务 7）时删除。所有小程序开发、验证与发布
> 均在独立仓库进行。

AI 装修渲染平台 C 端微信小程序仓库。本仓库与平台仓库 `wangjia-sh` 分离，
独立管理源码权限、分支保护、发布凭据与发布节奏。

> 本目录已冻结（2026-08-11，WX-REPO-001 任务 6），权威版本见独立仓库 tonycc/wangjia-sh-app。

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
- 分支与发布治理以独立仓库 `wangjia-sh-app` 的 README 为准（约定式保护）。
- 任何密钥、上传私钥、AppSecret 不得提交；Secret 仅在受保护 CI 环境或
  发布管理员本机持有。
