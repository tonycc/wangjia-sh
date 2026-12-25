# `@tonycc/plan-editor`

户型结构导入、自动家具布局、2D 家具符号与 3D 家具模型的唯一实现源。管理端运营布局与小程序共用本包。

## 消费方

- **wangjia-sh / admin-web**：npm workspace 依赖 `"@tonycc/plan-editor": "*"`。
- **wangjia-sh-app**：精确版本 tarball，例如 `"@tonycc/plan-editor": "file:vendor/tonycc-plan-editor-0.2.0.tgz"`。升级时在本仓执行 `npm --workspace packages/plan-editor run pack:vendor`，把产物拷到小程序 `vendor/` 并改依赖版本；小程序侧再 `npm install`、`npm run prepare:wechat-npm`，必要时「工具 → 构建 npm」。

不发布 npm registry。3D 场景（相机、光照、墙体、网格合并）、微信平台适配与页面壳不在本包内。

## 编辑草稿

- `createLayoutDraft`：从结构快照和运营布局创建，首次打开时自动布置家具
- `openLayoutDraft`：原样打开一份完整方案，保存时直接取 `draft.document`，不调用 `commitPreview()` 和 `acknowledge()`
- 两者都可传 `keepEmptyRooms: true`，房间清空后不再自动补家具

所有修改都可以用 `undo()`、`redo()` 逐步还原和恢复，最多 50 步。拖动等连续修改须用 `beginChange()` 和 `endChange()` 包起来，否则每次移动各算一步。

落地家具改尺寸时，靠墙的一侧不动，其余方向仍从中心伸缩。自行处理缩放手柄时，用 `fixedSides()` 取得不动的一侧，该方向上指针移动多少，尺寸就变多少。

从 0.9 升级：撤销不再保留之后的其他修改，而是先还原最近一步；拖动处需补上 `beginChange()` 和 `endChange()`。

## 3D 家具模型

3D 家具由单独入口 `@tonycc/plan-editor/furniture3d` 提供，主入口不引用它。本包不依赖 three，由使用方传入引擎：

```ts
import { createFurniture3DBuilder } from "@tonycc/plan-editor/furniture3d";

const build = createFurniture3DBuilder(engine); // engine 须满足 FurnitureEngine
const group = build(item, { keepWallClear });
```

- 尺寸单位为米，y 轴向上，局部坐标中家具背面朝 +z，返回的部件组未合并。
- 管理端传入 three 0.183；小程序的 three 为 r108，需自行适配几何类名，也可在适配层降低分段数或换用更轻的材质。
- `models.ts` 移植自 [floorplan-3d](https://github.com/wy51ai/floorplan-3d)（MIT），须保留文件头的许可声明。

## 构建产物

- `dist/esm`：ESM，供管理端 Vite / `import`（构建后为相对路径补 `.js`，供 Node/Vitest 原生 ESM）
- `dist/cjs`：CommonJS，供微信小程序 `miniprogram` 字段与 Node `require`（目录内自带 `package.json`；`polygon-clipping` 以 UMD 内嵌，不依赖微信再打 `splaytree`）

```sh
npm --workspace packages/plan-editor run test
npm --workspace packages/plan-editor run build
```
