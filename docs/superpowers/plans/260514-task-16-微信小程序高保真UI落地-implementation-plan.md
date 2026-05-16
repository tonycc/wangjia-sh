# 任务 16 微信小程序高保真 UI 落地实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

- 状态: 已完成
- 日期: 2026-05-14

**Goal:** 将已确认的 7 页 C 端 UI 设计稿落地到现有原生微信小程序，实现高保真主链路体验。

**Architecture:** 复用现有 `apps/wechat-miniapp` 原生小程序页面、服务封装和后端 API 契约，只重构 WXML/WXSS 和少量页面状态。所有外部户型库能力继续由后端封装，小程序只展示“选择省市、输入小区名、筛选户型、选择风格、生成效果、提交咨询”的 C 端体验。

**Tech Stack:** 微信原生小程序、TypeScript、WXML、WXSS、FastAPI OpenAPI 生成类型、`wx.request`。

---

## 1. 范围与约束

- 本任务只实现微信小程序高保真 UI，不修改后端 API schema、数据库迁移、管理端或 `packages/api-client/src/generated/*`。
- 小程序页面不得出现任何第三方户型库品牌名、Logo、密钥、`AppKey`、接口路径、`planId` 或技术状态文案。
- 最终流程固定为 7 页: 登录首页 -> 绑定手机号 -> 选择户型 -> 选择风格 -> AI 渲染中 -> 渲染结果 -> 提交咨询。
- 删除独立“确认户型”页面概念；确认动作合并到“选择户型”页底部的“下一步”。
- 视觉必须沿用已确认设计稿: 深绿色主按钮、暖调室内图、白底卡片、细边框、轻阴影、克制中文信息层级。
- 图片展示不得压缩页面比例；室内图使用固定容器和 `mode="aspectFill"`，户型图使用固定容器和 `mode="aspectFit"`。

## 2. 文件结构

- 修改: `docs/product/prototypes/wechat-miniapp-prototype.md`
  - 同步最终 7 页流程、删除确认户型页面、更新选择户型交互。
- 修改: `docs/product/prototypes/page-field-matrix.md`
  - 同步小程序页面字段，删除确认户型独立页面字段。
- 参考: `docs/product/prototypes/final-ui/wechat-miniapp-final-ui.png`
  - 当前已确认的 C 端小程序最终 UI 设计稿，是页面还原的视觉基准。
- 修改: `apps/wechat-miniapp/package.json`
  - 增加小程序 UI 契约验证命令。
- 新增: `apps/wechat-miniapp/scripts/validate-ui-contract.mjs`
  - 验证高保真 UI 必需素材、关键文案和禁止外露文案。
- 修改: `apps/wechat-miniapp/miniprogram/app.wxss`
  - 增加高保真通用视觉 tokens、卡片、按钮、输入框、图片比例容器。
- 新增: `apps/wechat-miniapp/miniprogram/assets/images/*`
  - 保存小程序静态室内图、风格图、户型图占位素材。
- 修改: `apps/wechat-miniapp/miniprogram/pages/login/*`
  - 还原设计稿中的深色全屏登录首页。
- 修改: `apps/wechat-miniapp/miniprogram/pages/phone-bind/*`
  - 还原绑定手机号页。
- 修改: `apps/wechat-miniapp/miniprogram/pages/plan-search/*`
  - 改为最终“选择户型”页。
- 修改: `apps/wechat-miniapp/miniprogram/pages/style-select/*`
  - 还原选择风格页并读取已选户型。
- 修改: `apps/wechat-miniapp/miniprogram/pages/render-wait/*`
  - 还原 AI 渲染中页，保留轮询逻辑。
- 修改: `apps/wechat-miniapp/miniprogram/pages/render-result/*`
  - 还原渲染结果页，保留结果读取和跳转咨询逻辑。
- 修改: `apps/wechat-miniapp/miniprogram/pages/lead-submit/*`
  - 还原提交咨询页，保留线索提交逻辑。

## 3. 实施任务

### Task 1: 同步产品文档与页面流程

**Files:**
- Modify: `docs/product/prototypes/wechat-miniapp-prototype.md`
- Modify: `docs/product/prototypes/page-field-matrix.md`

- [x] **Step 1: 更新主流程**

将小程序主路径改为:

```text
微信快捷登录 -> 绑定手机号 -> 选择户型 -> 选择风格 -> AI 渲染中 -> 渲染结果 -> 提交咨询
```

删除文档中独立“确认户型”页面描述，并把“搜索户型”统一改名为“选择户型”。

- [x] **Step 2: 更新选择户型页面字段**

选择户型页字段固定为:

```text
城市选择: 上海市
小区关键词: 输入小区名
房型筛选: 不限 / 2室 / 3室 / 4室
面积筛选: 不限 / 80-100 / 100-120 / 120+
结果字段: 户型名称、房室厅卫、面积、小区名称、户型缩略图、选中状态
主按钮: 下一步
```

- [x] **Step 3: 检查文档中禁止项**

运行:

```sh
rg -n "户型搜索页|户型确认页|搜索户型 ->|确认户型 ->|接口状态" docs/product/prototypes/wechat-miniapp-prototype.md docs/product/prototypes/page-field-matrix.md
rg -n "酷家乐" docs/product/prototypes/wechat-miniapp-prototype.md
```

预期: 小程序原型说明不再出现旧“搜索户型 -> 确认户型”流程、独立确认户型页面或第三方品牌可见文案。页面字段矩阵中的管理端“酷家乐接入配置”属于后台配置页，不属于小程序 C 端可见文案。

### Task 2: 建立小程序高保真视觉基建与素材

**Files:**
- Modify: `apps/wechat-miniapp/package.json`
- Create: `apps/wechat-miniapp/scripts/validate-ui-contract.mjs`
- Modify: `apps/wechat-miniapp/miniprogram/app.wxss`
- Create: `apps/wechat-miniapp/miniprogram/assets/images/login-hero.jpg`
- Create: `apps/wechat-miniapp/miniprogram/assets/images/interior-modern.jpg`
- Create: `apps/wechat-miniapp/miniprogram/assets/images/interior-natural.jpg`
- Create: `apps/wechat-miniapp/miniprogram/assets/images/interior-urban.jpg`
- Create: `apps/wechat-miniapp/miniprogram/assets/images/floorplan-a2.png`
- Create: `apps/wechat-miniapp/miniprogram/assets/images/floorplan-b1.png`
- Create: `apps/wechat-miniapp/miniprogram/assets/images/floorplan-c3.png`

- [x] **Step 1: 新增 UI 契约验证脚本并确认红灯**

新增 `validate:ui` 命令，检查以下契约:

```text
必需图片素材存在
全局样式包含 .screen、.soft-card、.forest-button、.muted-input、.image-cover、.floorplan-image
7 页关键文案存在
小程序页面不包含酷家乐、AppKey、planId、接口状态、任务 ID 等 C 端禁止外露文案
```

Run:

```sh
npm --prefix apps/wechat-miniapp run validate:ui
```

Expected: 在视觉基建和页面还原完成前失败，至少提示缺少图片素材或关键文案。

- [x] **Step 2: 新增全局样式 tokens**

在 `app.wxss` 增加统一样式类，保持现有 `.page`、`.primary-button` 等类名可用，并新增:

```css
.screen {
  min-height: 100vh;
  padding: 32rpx 28rpx 48rpx;
  background: #f7f6f1;
  color: #151a17;
}

.soft-card {
  background: #ffffff;
  border: 1rpx solid #e7e4dc;
  border-radius: 16rpx;
  box-shadow: 0 10rpx 28rpx rgba(34, 44, 38, 0.08);
}

.forest-button {
  width: 100%;
  height: 92rpx;
  border-radius: 46rpx;
  background: #0f5c45;
  color: #ffffff;
  font-size: 30rpx;
  font-weight: 700;
}

.muted-input {
  min-height: 76rpx;
  padding: 0 24rpx;
  background: #fbfaf7;
  border: 1rpx solid #e5e1d8;
  border-radius: 12rpx;
  color: #202620;
  font-size: 26rpx;
}

.image-cover {
  width: 100%;
  height: 100%;
}

.floorplan-image {
  width: 100%;
  height: 100%;
}
```

- [x] **Step 3: 准备素材**

把最终确认设计稿风格一致的室内图和户型图保存到 `assets/images/`。图片命名必须使用上方文件名；不得包含水印、二维码、第三方品牌或真实隐私信息。

- [x] **Step 4: 运行小程序类型检查与 UI 契约验证**

Run:

```sh
npm --prefix apps/wechat-miniapp run typecheck
npm --prefix apps/wechat-miniapp run validate:ui
```

Expected: `tsc --noEmit` 通过；`validate:ui` 在后续页面还原全部完成前可继续失败，但不得再提示视觉基建和素材缺失。

### Task 3: 落地登录首页与绑定手机号页

**Files:**
- Modify: `apps/wechat-miniapp/miniprogram/pages/login/index.wxml`
- Modify: `apps/wechat-miniapp/miniprogram/pages/login/index.wxss`
- Modify: `apps/wechat-miniapp/miniprogram/pages/login/index.ts`
- Modify: `apps/wechat-miniapp/miniprogram/pages/phone-bind/index.wxml`
- Modify: `apps/wechat-miniapp/miniprogram/pages/phone-bind/index.wxss`
- Modify: `apps/wechat-miniapp/miniprogram/pages/phone-bind/index.ts`

- [x] **Step 1: 登录页还原最终设计**

登录页 WXML 保留现有模拟登录方法，结构按以下信息组织:

```text
Logo: WANGJIA AI INTERIOR / AI 装修渲染平台
主标题: 让户型 先看见 理想的家
说明: 从配套户型到 AI 空间效果图，先预览客厅、卧室与厨房的完整装修气质。
特性: 高颜值渲染 / 多风格选择 / 隐私安全保障
按钮: 微信快捷登录
协议: 登录即同意《用户协议》与《隐私政策》
```

按钮继续调用现有登录逻辑并跳转 `pages/phone-bind/index`。

- [x] **Step 2: 绑定手机号页还原最终设计**

绑定页保留现有 `bindPhone` 调用，页面信息固定为:

```text
标题: 绑定手机号
状态: 微信授权已成功
字段: 手机号
额度卡片: 本次渲染免费次数 8次
说明: 仅用于账号安全验证 / 严格保护您的隐私信息 / 不会向第三方泄露您的数据
按钮: 确认并继续
```

- [x] **Step 3: 验证跳转链路**

Run:

```sh
npm --prefix apps/wechat-miniapp run typecheck
npm --prefix apps/wechat-miniapp run lint
```

Expected: 类型检查和 lint 通过。

### Task 4: 重构选择户型页

**Files:**
- Modify: `apps/wechat-miniapp/miniprogram/pages/plan-search/index.wxml`
- Modify: `apps/wechat-miniapp/miniprogram/pages/plan-search/index.wxss`
- Modify: `apps/wechat-miniapp/miniprogram/pages/plan-search/index.ts`

- [x] **Step 1: 调整页面状态模型**

`index.ts` 保留 `searchFloorplans`、`saveSelectedPlan`，新增筛选状态:

```ts
data: {
  areaRanges: ["不限", "80-100", "100-120", "120+"],
  city: "上海市",
  community: "",
  roomOptions: ["不限", "2室", "3室", "4室"],
  selectedAreaRange: "不限",
  selectedPlanId: "",
  selectedRoom: "不限",
}
```

- [x] **Step 2: 用一行搜索控件替换旧表单**

WXML 顶部搜索区固定为同一行:

```xml
<view class="search-row soft-card">
  <view class="city-select" bindtap="handleCityTap">上海市</view>
  <input class="community-input" value="{{community}}" placeholder="输入小区名" bindinput="handleCommunityInput" />
</view>
```

不得添加小区自动关联列表。

- [x] **Step 3: 实现筛选 chips 与结果选择**

页面展示:

```text
筛选户型
房型: 不限 / 2室 / 3室 / 4室
面积: 不限 / 80-100 / 100-120 / 120+
匹配到 N 个户型
```

点击户型卡片只更新 `selectedPlanId`，点击底部“下一步”时再调用 `saveSelectedPlan` 并跳转风格选择。

- [x] **Step 4: 验证无确认户型页面跳转**

Run:

```sh
rg -n "confirm|确认户型|plan-confirm" apps/wechat-miniapp/miniprogram
npm --prefix apps/wechat-miniapp run typecheck
```

Expected: 不存在确认户型页面或跳转；类型检查通过。

### Task 5: 还原选择风格页

**Files:**
- Modify: `apps/wechat-miniapp/miniprogram/pages/style-select/index.wxml`
- Modify: `apps/wechat-miniapp/miniprogram/pages/style-select/index.wxss`
- Modify: `apps/wechat-miniapp/miniprogram/pages/style-select/index.ts`

- [x] **Step 1: 增加顶部户型摘要卡**

摘要卡展示已选户型:

```text
阳光花园 A2
2室2厅1厨1卫 · 89m²
剩余渲染次数 8/8
```

如果后端返回字段不同，使用已有 `FloorPlanSearchResult` 字段映射到 `community_name`、`name`、`area_square_meters`、`room_summary`。

- [x] **Step 2: 还原风格卡片**

风格列表展示三张卡:

```text
现代雅致（推荐）
温润自然
都会精装
```

后端模板名称不一致时，仍使用后端 `id` 创建任务，显示层用设计稿文案映射。

- [x] **Step 3: 保留创建任务逻辑**

底部按钮文案改为:

```text
开始 AI 渲染（消耗 2 次）
```

点击后继续调用现有 `createRenderJob` 并跳转 `pages/render-wait/index`。

- [x] **Step 4: 执行类型检查**

Run:

```sh
npm --prefix apps/wechat-miniapp run typecheck
```

Expected: 通过。

### Task 6: 还原渲染中、渲染结果与提交咨询页

**Files:**
- Modify: `apps/wechat-miniapp/miniprogram/pages/render-wait/index.wxml`
- Modify: `apps/wechat-miniapp/miniprogram/pages/render-wait/index.wxss`
- Modify: `apps/wechat-miniapp/miniprogram/pages/render-wait/index.ts`
- Modify: `apps/wechat-miniapp/miniprogram/pages/render-result/index.wxml`
- Modify: `apps/wechat-miniapp/miniprogram/pages/render-result/index.wxss`
- Modify: `apps/wechat-miniapp/miniprogram/pages/render-result/index.ts`
- Modify: `apps/wechat-miniapp/miniprogram/pages/lead-submit/index.wxml`
- Modify: `apps/wechat-miniapp/miniprogram/pages/lead-submit/index.wxss`
- Modify: `apps/wechat-miniapp/miniprogram/pages/lead-submit/index.ts`

- [x] **Step 1: 渲染中页保留轮询**

保留每 3 秒轮询逻辑，只更新视觉。页面展示:

```text
正在为您生成理想的家
62%
当前空间: 客厅
户型快照 / 结构解析 / AI 渲染中 / 质检优化
```

实际百分比可根据现有状态映射，不新增后端字段。

- [x] **Step 2: 渲染结果页还原画廊**

结果页展示:

```text
部分空间渲染成功
2/3 成功
客厅 · 现代雅致
主卧
厨房
次卧 生成中
本次渲染信息
咨询设计师，优化方案
返回首页
```

保留现有 `resultAssets` 数据来源；如果模拟图片无法预览，展示本地室内图作为视觉兜底。

- [x] **Step 3: 提交咨询页还原表单**

表单字段保持:

```text
称呼
所在城市
手机号
备注（选填）
```

提交继续调用现有 `POST /api/v1/render-jobs/{job_id}/leads` 封装。

- [x] **Step 4: 执行类型检查和 lint**

Run:

```sh
npm --prefix apps/wechat-miniapp run typecheck
npm --prefix apps/wechat-miniapp run lint
```

Expected: 全部通过。

### Task 7: 全链路验收与计划状态更新

**Files:**
- Modify: `docs/superpowers/plans/2026-05-02-ai-interior-platform-mvp-implementation-plan.md`
- Modify: `docs/superpowers/plans/260514-task-16-微信小程序高保真UI落地-implementation-plan.md`
- Modify: `docs/project-progress.md`

- [x] **Step 1: 执行自动验证**

Run:

```sh
npm --prefix apps/wechat-miniapp run validate:project
npm --prefix apps/wechat-miniapp run validate:ui
npm --prefix apps/wechat-miniapp run typecheck
npm --prefix apps/wechat-miniapp run lint
git diff --check
```

Expected:

```text
validate:project 通过
validate:ui 通过
typecheck 通过
lint 通过
git diff --check 无输出
```

- [x] **Step 2: 微信开发者工具手动验收**

打开 `apps/wechat-miniapp`，按以下链路检查:

```text
登录首页 -> 绑定手机号 -> 选择户型 -> 选择风格 -> AI 渲染中 -> 渲染结果 -> 提交咨询
```

验收重点:

```text
页面比例正常，无横向压缩
选择户型页无小区自动关联数据
无独立确认户型页
无第三方品牌或技术字段外露
按钮、卡片、图片比例与设计稿一致
接口错误、加载、空态可读
```

历史阻塞记录（2026-05-14）:

```text
已尝试使用 /Applications/wechatwebdevtools.app/Contents/MacOS/cli open --project /Users/max/projects/wangjia-sh/apps/wechat-miniapp 打开项目。
CLI 已启动 IDE 服务端口，但打开项目返回 code 10: 需要重新登录。
由于需要用户本人登录微信开发者工具，本步骤无法由当前 agent 继续完成。
```

手动验收进展（2026-05-16）:

```text
微信开发者工具已能进入页面并反馈问题。
已修复登录页本地 session 自动跳转导致看不到品牌首页的问题。
已修复登录页默认导航栏导致首屏位置下移的问题。
已修复登录按钮文字垂直不居中的问题。
已删除绑定手机号、选择户型、选择风格、AI 渲染中、渲染结果、提交咨询页面内容区重复标题。
用户确认微信开发者工具中已完成完整链路验收。
```

- [x] **Step 3: 更新计划状态**

所有验证通过后，将主实施计划中任务 16 状态改为 `已完成`，并勾选本计划已完成步骤。当前自动验证已通过，微信开发者工具完整链路验收已由用户确认完成，因此主任务已更新为 `已完成`。

## 4. 验证命令汇总

```sh
npm --prefix apps/wechat-miniapp run validate:project
npm --prefix apps/wechat-miniapp run validate:ui
npm --prefix apps/wechat-miniapp run typecheck
npm --prefix apps/wechat-miniapp run lint
git diff --check
```

## 5. 自检结论

- 规格覆盖: 已覆盖最终 7 页设计稿、选择户型简化、删除确认户型、禁止第三方标识、页面比例不压缩。
- 占位扫描: 本计划不包含 `TBD`、`TODO` 或未定义任务。
- 类型一致性: 继续使用现有 `FloorPlanSearchResult`、`StyleTemplate`、`RenderJob`、`ConsultLead` 类型，不手写 API DTO。
- 验证状态: 自动验证已通过；微信开发者工具完整 7 页链路验收已由用户确认通过。
