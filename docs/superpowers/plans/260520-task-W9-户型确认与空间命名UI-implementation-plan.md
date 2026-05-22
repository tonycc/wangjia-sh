# 任务 W9: 户型确认与空间命名 UI 实施计划

状态: 已完成

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 在微信小程序“选择户型”和“选择风格”之间新增确认户型页，展示 2D 户型图、轻量 3D 结构预览，并允许用户通过预设选项调整空间命名。

**Architecture:** 本任务只改微信小程序 UI 与本地页面状态，不改后端 API、OpenAPI、API client 或数据库。新增 `floorplan-confirm` 页面读取现有本地已选户型，维护页面内 `rooms`、`viewMode` 和 `selectedRoomId` 状态，确认后进入现有 `style-select`。

**Tech Stack:** 微信原生小程序 TypeScript、WXML、WXSS、现有 `services/api.ts` 本地户型缓存、现有 `guardProtectedPage`、现有 `bottom-tab` 组件、现有小程序验证脚本。

---

## 任务目标

- 新增 `pages/floorplan-confirm/index` 页面。
- `plan-search` 下一步跳转从 `style-select` 改为 `floorplan-confirm`。
- 确认户型页默认展示 2D 户型结构，并支持切换轻量 3D 结构预览。
- 点击空间后，底部展示预设空间名称选项。
- 选择空间名称后直接更新空间标签，不提供手工输入。
- 点击“确定”后进入现有 `style-select`。
- 更新微信小程序项目校验和 UI 契约校验，覆盖新页面注册、守卫、底部导航和关键文案。

## 涉及文件或模块

- 新增: `apps/wechat-miniapp/miniprogram/pages/floorplan-confirm/index.json`
- 新增: `apps/wechat-miniapp/miniprogram/pages/floorplan-confirm/index.ts`
- 新增: `apps/wechat-miniapp/miniprogram/pages/floorplan-confirm/index.wxml`
- 新增: `apps/wechat-miniapp/miniprogram/pages/floorplan-confirm/index.wxss`
- 修改: `apps/wechat-miniapp/miniprogram/app.json`
- 修改: `apps/wechat-miniapp/miniprogram/pages/plan-search/index.ts`
- 修改: `apps/wechat-miniapp/scripts/validate-project-config.mjs`
- 修改: `apps/wechat-miniapp/scripts/validate-ui-contract.mjs`
- 修改: `docs/superpowers/plans/260517-wechat-miniapp-full-function-implementation-plan.md`
- 修改: `docs/superpowers/plans/2026-05-02-ai-interior-platform-mvp-implementation-plan.md`
- 新增: `docs/superpowers/specs/2026-05-20-wechat-floorplan-confirm-space-naming-design.md`
- 新增: `docs/superpowers/plans/260520-task-W9-户型确认与空间命名UI-implementation-plan.md`

## 上下游影响

- 上游依赖: W2 会话守卫、W4.5 自定义底部导航、现有 `plan-search` 本地选中户型缓存。
- 下游影响: `style-select` 继续读取已选户型，渲染任务创建逻辑不变。
- API 契约影响: 无。
- 数据库影响: 无。
- 安全影响: 不新增密钥、手机号、openid、session token 或真实用户隐私数据。

## 开发步骤

- [x] **步骤 1: 写入设计文档**

  新增 `docs/superpowers/specs/2026-05-20-wechat-floorplan-confirm-space-naming-design.md`，记录页面流转、2D/3D 展示、空间名称选择器、非目标和验证口径。

- [x] **步骤 2: 新增任务级实施计划并关联主计划**

  新增本文件，并在微信端全功能计划中新增 W9 任务。在 MVP 主计划中补充微信端全功能计划当前承接 W9。

- [x] **步骤 3: 更新校验脚本形成红灯**

  修改 `apps/wechat-miniapp/scripts/validate-project-config.mjs`:

  - `expectedPages` 增加 `pages/floorplan-confirm/index`，位置在 `pages/plan-search/index` 和 `pages/style-select/index` 之间。
  - `protectedPages` 增加 `pages/floorplan-confirm/index`。
  - `bottomTabPages` 增加 `pages/floorplan-confirm/index`。

  修改 `apps/wechat-miniapp/scripts/validate-ui-contract.mjs`:

  - `requiredPageSnippets` 增加 `miniprogram/pages/floorplan-confirm/index.wxml`。
  - 关键文案包含 `2D`、`3D`、`准确的空间名称生成的效果图精准度更高`、`选择空间名称`、`客餐厅`、`主卧`、`厨房`、`卫生间`、`确定`。

  运行:

  ```sh
  npm --prefix apps/wechat-miniapp run validate:project
  npm --prefix apps/wechat-miniapp run validate:ui
  ```

  预期: 先失败，原因是 `floorplan-confirm` 页面尚未创建或未注册。

- [x] **步骤 4: 新增确认户型页面骨架**

  新增页面文件:

  - `index.json`: 设置 `navigationBarTitleText` 为 `AI轻设计`。
  - `index.ts`: 调用 `guardProtectedPage({ requirePhoneBound: true })`，读取 `getSelectedPlan()`，缺少户型时展示错误。
  - `index.wxml`: 页面根节点使用 `screen screen-with-tab floorplan-confirm-page`，挂载 `<bottom-tab active="home" />`。
  - `index.wxss`: 定义确认页独立布局。

- [x] **步骤 5: 实现 2D 户型图与空间选择**

  在 `index.ts` 定义本地空间数据:

  ```ts
  type ViewMode = "2d" | "3d";

  type ConfirmRoom = {
    id: string;
    name: string;
    areaText: string;
    className: string;
  };
  ```

  默认空间:

  - 客餐厅，29.50㎡
  - 主卧，16.88㎡
  - 次卧1，8.83㎡
  - 次卧2，6.53㎡
  - 厨房，5.59㎡
  - 卫生间，4.03㎡
  - 阳台，7.61㎡
  - 阳台2，2.46㎡

  实现:

  - `handleSelectRoom`
  - `handleSelectRoomName`
  - `handleSwitchMode`

- [x] **步骤 6: 实现底部空间名称选择器**

  默认选项:

  ```ts
  const ROOM_NAME_OPTIONS = [
    "客餐厅",
    "主卧",
    "次卧",
    "儿童房",
    "厨房",
    "卫生间",
    "阳台",
    "书房",
    "玄关",
    "衣帽间",
    "储物间",
    "其他",
  ];
  ```

  交互:

  - 未选中空间时，底部提示用户点击户型图空间。
  - 选中空间后展示名称选项。
  - 点击名称后立即更新当前空间的 `name`。
  - 不出现 `<input>`、`textarea` 或自由输入文案。

- [x] **步骤 7: 实现 3D 结构预览**

  3D 模式使用 WXSS 轻量等距结构图表达墙体分隔，包含与 2D 空间一致的名称和面积信息。该模式只做静态结构预览，不做真实漫游或旋转。

- [x] **步骤 8: 串联页面跳转**

  修改 `apps/wechat-miniapp/miniprogram/pages/plan-search/index.ts`:

  - `handleNext()` 保存已选户型后跳转到 `/pages/floorplan-confirm/index`。

  `floorplan-confirm`:

  - `handleBack()` 使用 `wx.navigateBack()`，失败时 `wx.reLaunch({ url: "/pages/plan-search/index" })`。
  - `handleConfirm()` 使用 `wx.navigateTo({ url: "/pages/style-select/index" })`。

- [x] **步骤 9: 执行自动验证**

  执行:

  ```sh
  npm --prefix apps/wechat-miniapp run validate:project
  npm --prefix apps/wechat-miniapp run validate:ui
  npm --prefix apps/wechat-miniapp run typecheck
  npm --prefix apps/wechat-miniapp run lint
  git diff --check
  ```

  预期: 全部通过。

- [x] **步骤 10: 同步任务完成状态**

  验证通过后更新:

  - 本任务级计划状态改为 `已完成`。
  - 本任务所有已完成步骤勾选。
  - `docs/superpowers/plans/260517-wechat-miniapp-full-function-implementation-plan.md` 中 W9 状态改为 `已完成`。
  - `docs/superpowers/plans/2026-05-02-ai-interior-platform-mvp-implementation-plan.md` 中微信端全功能计划说明补充 W9 已完成。

## 验证方式

- 小程序项目配置校验: `npm --prefix apps/wechat-miniapp run validate:project`
- 小程序 UI 契约校验: `npm --prefix apps/wechat-miniapp run validate:ui`
- 小程序 TypeScript: `npm --prefix apps/wechat-miniapp run typecheck`
- 小程序 lint: `npm --prefix apps/wechat-miniapp run lint`
- 空白检查: `git diff --check`

## 可能影响的上下游模块

- `plan-search` 的下一步不再直接进入风格页，而是先进入确认户型页。
- `style-select` 不需要感知空间命名，本次仍读取原本的已选户型。
- 等待页、结果页、任务中心和后端渲染链路不受影响。
- 新页面属于登录后核心业务页，必须保留 `guardProtectedPage` 和 `bottom-tab`。

## 当前进度

- 已确认 A 方案。
- 已根据用户反馈调整为空间名称预设选择，不提供手工输入。
- 已新增设计文档。
- 已新增任务级实施计划。
- 已更新小程序项目校验和 UI 契约校验，并确认红灯:
  - `npm --prefix apps/wechat-miniapp run validate:project`: 失败，缺少 `pages/floorplan-confirm/index` 注册。
  - `npm --prefix apps/wechat-miniapp run validate:ui`: 失败，缺少 `miniprogram/pages/floorplan-confirm/index.wxml`。
- 已新增确认户型页，完成 2D 户型图、轻量 3D 结构预览、空间选择和底部预设名称选择器。
- 已将选择户型页下一步串联到确认户型页，确认后进入现有风格选择页。

## 验证结果（2026-05-20）

- `npm --prefix apps/wechat-miniapp run validate:project`: 通过。
- `npm --prefix apps/wechat-miniapp run validate:ui`: 通过。
- `npm --prefix apps/wechat-miniapp run typecheck`: 通过。
- `npm --prefix apps/wechat-miniapp run lint`: 通过。
- `git diff --check`: 通过。
