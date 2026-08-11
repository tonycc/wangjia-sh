# 本地开发说明

本仓库（`wangjia-sh-app`）是微信小程序的独立仓库，不依赖平台仓库的父目录、
根 `node_modules` 或相对路径源码。与平台后端的联调通过 API 地址解耦。

## 首次安装

```sh
# 需要具有 read:packages 权限且已获包级 Read 授权的 GitHub 凭据（私有契约包 @tonycc/api-client）
export CONTRACT_PACKAGE_READ_TOKEN='YOUR_READ_PACKAGES_TOKEN'  # 或 $(gh auth token)（需 read:packages）
npm ci
```

仓库根目录的 `.npmrc` 已将 `@tonycc` scope 映射到 GitHub Packages，Token 只通过
环境变量注入，不写入任何文件。

## 日常验证

```sh
npm run typecheck          # TypeScript 类型检查
npm run lint               # ESLint
npm test                   # Vitest 单元测试
npm run validate:project   # 小程序项目配置校验
npm run validate:ui        # UI 契约校验
npm run check:ai-render-retired-paths  # AI 旧路径/敏感信息静态扫描
```

## 与平台后端联调

小程序只通过 `miniprogram/config/env.ts` 中的 API 地址访问平台服务：

| 环境 | API 地址 | 说明 |
| --- | --- | --- |
| develop | `http://127.0.0.1:8001` | 本地后端 |
| trial | `https://gzzyai.com` | 体验版 |
| release | `https://gzzyai.com` | 正式版 |

本地联调步骤：

1. 在另一个目录 clone 平台仓库 `wangjia-sh`，按其 `apps/api/.env.example`
   配置 `apps/api/.env`，然后在平台仓库根目录执行 `npm run start:local`。
2. 确认 `curl http://127.0.0.1:8001/healthz` 正常。
3. 用微信开发者工具打开本仓库，开启“不校验合法域名”，使用 develop 环境联调。

小程序侧不需要平台仓库的写权限，也不需要启动管理端。

## API 契约升级

- 契约类型来自 `@tonycc/api-client`（GitHub Packages，精确版本 pin）。
- 后端契约更新后，由平台仓库发布新版本契约包；本仓库通过修改
  `package.json` 中的精确版本号升级，并重新 `npm install`。
- 升级契约版本后必须执行全量验证命令；破坏性契约变更遵循平台侧的兼容策略，
  不允许小程序与后端同时发布破坏性变更。

## 微信开发者工具配置

- `project.config.json`：已提交，包含 AppID 与编译设置。
- `project.private.config.json`：仅本地，已被 `.gitignore` 忽略，不得提交。
- 上传私钥、AppSecret 等发布凭据只保存在发布管理员本机或受保护 CI Secret 中。
- **每次全新 clone 后首次打开项目，必须执行“工具 → 构建 npm”**：3D 空间预览组件
  依赖 `threejs-miniprogram`，未构建 npm 时空间预览画布会空白（页面其他区域正常）。
