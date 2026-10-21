# `@tonycc/plan-editor`

户型结构导入、自动家具布局与 2D 家具符号的唯一实现源。管理端运营布局与小程序共用本包。

## 消费方

- **wangjia-sh / admin-web**：npm workspace 依赖 `"@tonycc/plan-editor": "*"`。
- **wangjia-sh-app**：精确版本 tarball，例如 `"@tonycc/plan-editor": "file:vendor/tonycc-plan-editor-0.2.0.tgz"`。升级时在本仓执行 `npm --workspace packages/plan-editor run pack:vendor`，把产物拷到小程序 `vendor/` 并改依赖版本；小程序侧再 `npm install`、`npm run prepare:wechat-npm`，必要时「工具 → 构建 npm」。

不发布 npm registry。`view3d`、微信平台适配与页面壳不在本包内。

## 构建产物

- `dist/esm`：ESM，供管理端 Vite / `import`（构建后为相对路径补 `.js`，供 Node/Vitest 原生 ESM）
- `dist/cjs`：CommonJS，供微信小程序 `miniprogram` 字段与 Node `require`（目录内自带 `package.json`；`polygon-clipping` 以 UMD 内嵌，不依赖微信再打 `splaytree`）

```sh
npm --workspace packages/plan-editor run test
npm --workspace packages/plan-editor run build
```
