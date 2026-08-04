import { existsSync, readFileSync } from "node:fs";
import { join } from "node:path";

const root = process.cwd();

const requiredAssets = [
  "miniprogram/assets/images/login-hero.jpg",
  "miniprogram/assets/images/interior-modern.jpg",
  "miniprogram/assets/images/interior-natural.jpg",
  "miniprogram/assets/images/interior-urban.jpg",
  "miniprogram/assets/images/floorplan-a2.png",
  "miniprogram/assets/images/floorplan-b1.png",
  "miniprogram/assets/images/floorplan-c3.png",
];

const requiredGlobalClasses = [
  ".screen",
  ".soft-card",
  ".forest-button",
  ".muted-input",
  ".image-cover",
  ".floorplan-image",
];

const requiredPageSnippets = {
  "miniprogram/components/bottom-tab/index.wxml": [
    "首页",
    "我的设计",
    "我的",
  ],
  "miniprogram/pages/lead-submit/index.wxml": [
    "为您提供更专业的设计建议",
    "请填写方便设计顾问联系的手机号码",
    "提交专属咨询",
    "我们将严格保护您的隐私信息",
  ],
  "miniprogram/pages/lead-success/index.wxml": [
    "咨询已提交",
    "我们已收到您的咨询",
    "预计联系时间",
    "返回首页",
    "<bottom-tab",
  ],
  "miniprogram/components/login-sheet/index.wxml": [
    "微信登录",
    "《用户协议》",
    "《隐私政策》",
    'open-type="getPhoneNumber"',
    "handleToggleAgreed",
    "handleOpenAgreement",
    "handleOpenPrivacy",
  ],
  "miniprogram/pages/phone-bind/index.wxml": [
    "微信授权已成功",
    'open-type="getPhoneNumber"',
    "今日空间渲染额度",
    "{{quota.remaining}}/{{quota.daily_limit}}次",
    "确认并继续",
  ],
  "miniprogram/pages/profile/index.wxml": [
    "个人中心",
    "空间渲染额度",
    "{{remainingQuota}}",
    "{{dailyQuotaLimit}}",
    "我的设计方案",
    "我的收藏",
    "预约记录",
    "我的报价单",
  ],
  "miniprogram/pages/plan-search/index.wxml": [
    "定位当前城市",
    "筛选户型",
    "最新户型",
    "下一步",
  ],
  "miniprogram/pages/floorplan-confirm/index.wxml": [
    "2D",
    "鸟瞰",
    "准确的空间名称生成的效果图精准度更高",
    "选择空间名称",
    "客餐厅",
    "主卧",
    "厨房",
    "卫生间",
    "下一步",
    "关闭",
    "panel-close-icon",
    'wx:if="{{showRoomNamePanel}}"',
  ],
  "miniprogram/pages/render-result/index.wxml": [
    "hero-wrap",
    "tag-row",
    "我的户型图",
    "重新生成",
    "room-strip",
  ],
  "miniprogram/pages/render-wait/index.wxml": [
    "正在为您生成理想的家",
    "正在解析户型",
    "正在生成效果图",
    "当前空间",
    "网络波动",
    "生成失败",
    "任务已过期",
    "任务中心查看",
    "继续等待",
  ],
  "miniprogram/pages/style-select/index.wxml": [
    "选择您喜欢的装修风格",
    "下一步：查看户型布局",
  ],
  "miniprogram/pages/layout-confirm/index.wxml": [
    "户型布局图",
    "布局",
    "空间",
    "全屋",
    "space-tabs",
    "渲染",
    "geo-stage",
    "createRenderJob",
    "<bottom-tab",
  ],
  "miniprogram/pages/task-list/index.wxml": [
    "任务中心",
    "全部",
    "进行中",
    "查看详情",
  ],
  "miniprogram/pages/task-detail/index.wxml": [
    "任务详情",
    "户型信息",
    "场景进度",
    "返回任务中心",
    "查看结果",
    "继续等待",
  ],
  "miniprogram/pages/user-agreement/index.wxml": [
    "用户协议",
    "平台服务说明",
    "用户授权说明",
  ],
  "miniprogram/pages/privacy-policy/index.wxml": [
    "隐私政策",
    "信息收集范围",
    "模糊位置使用说明",
    "用户权利说明",
  ],
};

const forbiddenVisibleSnippets = [
  "酷家乐",
  "AppKey",
  "接口状态",
  "任务 ID",
  "planId",
  "/api/",
  "openid",
  "session_token",
  "AppSecret",
  "真实密钥",
  "13800000000",
];

const visiblePageFiles = Object.keys(requiredPageSnippets);
const coreScriptFiles = [
  "miniprogram/components/login-sheet/index.ts",
  "miniprogram/pages/phone-bind/index.ts",
  "miniprogram/pages/plan-search/index.ts",
  "miniprogram/pages/floorplan-confirm/index.ts",
  "miniprogram/pages/style-select/index.ts",
  "miniprogram/pages/layout-confirm/index.ts",
  "miniprogram/pages/render-wait/index.ts",
  "miniprogram/pages/render-result/index.ts",
  "miniprogram/pages/lead-submit/index.ts",
  "miniprogram/pages/lead-success/index.ts",
  "miniprogram/pages/task-list/index.ts",
  "miniprogram/pages/task-detail/index.ts",
  "miniprogram/pages/profile/index.ts",
  "miniprogram/services/subscribe-message.ts",
];
const failures = [];

function readText(relativePath) {
  return readFileSync(join(root, relativePath), "utf8");
}

for (const asset of requiredAssets) {
  if (!existsSync(join(root, asset))) {
    failures.push(`缺少素材: ${asset}`);
  }
}

const globalStyles = readText("miniprogram/app.wxss");
for (const className of requiredGlobalClasses) {
  if (!globalStyles.includes(className)) {
    failures.push(`全局样式缺少 ${className}`);
  }
}

for (const [file, snippets] of Object.entries(requiredPageSnippets)) {
  if (!existsSync(join(root, file))) {
    failures.push(`缺少页面文件: ${file}`);
    continue;
  }

  const source = readText(file);
  for (const snippet of snippets) {
    if (!source.includes(snippet)) {
      failures.push(`${file} 缺少关键文案: ${snippet}`);
    }
  }
}

const layoutConfirmWxmlPath = "miniprogram/pages/layout-confirm/index.wxml";
if (existsSync(join(root, layoutConfirmWxmlPath))) {
  const layoutConfirmWxml = readText(layoutConfirmWxmlPath);
  if (/<button[\s>][\s\S]*class="render-action"/.test(layoutConfirmWxml)) {
    failures.push("户型布局确认页渲染入口不应使用原生 button，避免默认按钮样式撑开底部工具条");
  }
}

const planSearchMarkup = readText("miniprogram/pages/plan-search/index.wxml");
const planSearchStyles = readText("miniprogram/pages/plan-search/index.wxss");
const planSearchScript = readText("miniprogram/pages/plan-search/index.ts");
for (const snippet of [
  "search-shell",
  "search-icon",
  "plan-grid",
  "plan-image-shell",
  "plan-selected-badge",
  "最新户型",
  "历史查询",
]) {
  if (!planSearchMarkup.includes(snippet)) {
    failures.push(`选择户型页缺少参考图双列结构: ${snippet}`);
  }
}
for (const snippet of [
  'mode="multiSelector"',
  'range="{{areaPickerRange}}"',
  'value="{{areaPickerValue}}"',
  'bindcolumnchange="handleAreaColumnChange"',
  'bindchange="handleAreaChange"',
  "{{cityNames[selectedCityIndex] || '城市'}}",
]) {
  if (!planSearchMarkup.includes(snippet)) {
    failures.push(`选择户型页缺少省市联动选择器: ${snippet}`);
  }
}
for (const snippet of [
  "areaPickerRange",
  "areaPickerValue",
  "handleAreaColumnChange",
  "handleAreaChange",
  "getFuzzyLocation",
  "findNearestCatalogCity",
  "handleLocateCurrentCity",
  "getSelectedPlanHistory",
  "displayPlans",
]) {
  if (!planSearchScript.includes(snippet)) {
    failures.push(`选择户型页脚本缺少省市联动逻辑: ${snippet}`);
  }
}
if (planSearchScript.includes("saveRecentFloorplans(results)")) {
  failures.push("选择户型页历史记录只能保存用户点击下一步确认的户型，不能保存整个搜索结果集");
}
for (const snippet of [
  'bindchange="handleProvinceChange"',
  'bindchange="handleCityChange"',
]) {
  if (planSearchMarkup.includes(snippet)) {
    failures.push(`选择户型页不应继续使用独立省市选择器: ${snippet}`);
  }
}
for (const snippet of [
  "grid-template-columns: repeat(2, minmax(0, 1fr));",
  ".search-shell",
  ".plan-image-shell",
  ".plan-selected-badge",
]) {
  if (!planSearchStyles.includes(snippet)) {
    failures.push(`选择户型页缺少参考图双列样式: ${snippet}`);
  }
}

const renderResultWxmlPath = "miniprogram/pages/render-result/index.wxml";
if (existsSync(join(root, renderResultWxmlPath))) {
  const renderResultWxml = readText(renderResultWxmlPath);
  if (renderResultWxml.includes("action-icon-list") || renderResultWxml.includes("handleOpenTaskCenter")) {
    failures.push("渲染结果页底部快捷操作不应保留重复的任务按钮，避免右侧露出半个按钮");
  }
}

const renderModelScript = readText("miniprogram/models/render.ts");
const renderResultD4Script = readText("miniprogram/pages/render-result/index.ts");
const renderSpaceD4Script = readText("miniprogram/pages/render-space/index.ts");
const renderWaitD4Script = readText("miniprogram/pages/render-wait/index.ts");
const taskDetailD4Script = readText("miniprogram/pages/task-detail/index.ts");
for (const snippet of [
  "getSelectedSceneAsset",
  "getSelectedRenderAssets",
  'asset.status === "selected"',
  "input_",
  "capability_",
  "provider_",
  "quality_",
  "asset_",
  "storage_",
  "database_",
  "deadline_",
  "system_automatic_recovery_exhausted",
]) {
  if (!renderModelScript.includes(snippet)) {
    failures.push(`渲染共享模型缺少 D4 selected-only 或稳定失败分类: ${snippet}`);
  }
}
for (const snippet of [
  "getSelectedSceneAsset",
  "confirmRegeneration",
  "当前结果会保留",
  "/pages/render-space/index",
]) {
  if (!renderResultD4Script.includes(snippet)) {
    failures.push(`渲染结果页缺少 D4 结果或重新生成边界: ${snippet}`);
  }
}
for (const forbidden of [
  "displayable[0]",
  "retryRenderScene",
  "createRenderJob",
  "failure_summary",
  "failure_reason",
]) {
  if (renderResultD4Script.includes(forbidden)) {
    failures.push(`渲染结果页不得回退旧资产、直接发起任务或展示自由失败文本: ${forbidden}`);
  }
}
if (renderSpaceD4Script.includes("firstImageUrl") || renderSpaceD4Script.includes("let fallback")) {
  failures.push("逐空间效果页不得把其他场景或 candidate 资产作为 selected 终图兜底");
}
if (renderWaitD4Script.includes("failure_summary") || taskDetailD4Script.includes("failure_reason")) {
  failures.push("等待页和任务详情不得直接展示后端自由失败文本");
}

for (const file of visiblePageFiles) {
  if (!existsSync(join(root, file))) {
    continue;
  }

  const source = readText(file);
  if (source.includes("screen-header") || source.includes("screen-title")) {
    failures.push(`${file} 不应包含内容区重复页面标题`);
  }
  for (const snippet of forbiddenVisibleSnippets) {
    if (source.includes(snippet)) {
      failures.push(`${file} 包含 C 端禁止外露文案: ${snippet}`);
    }
  }
}

for (const file of coreScriptFiles) {
  if (!existsSync(join(root, file))) {
    continue;
  }

  const source = readText(file);
  for (const snippet of forbiddenVisibleSnippets) {
    if (source.includes(snippet)) {
      failures.push(`${file} 包含 C 端禁止外露片段: ${snippet}`);
    }
  }
}

const loginSheetScript = readText("miniprogram/components/login-sheet/index.ts");
const loginSheetMarkup = readText("miniprogram/components/login-sheet/index.wxml");
for (const snippet of ["wx.login", "wechatLogin", "bindWechatPhone"]) {
  if (!loginSheetScript.includes(snippet)) {
    failures.push(`登录组件脚本缺少真实微信登录链路: ${snippet}`);
  }
}
for (const snippet of ["agreed", "handleToggleAgreed", "handleOpenAgreement", "handleOpenPrivacy"]) {
  if (!loginSheetScript.includes(snippet)) {
    failures.push(`登录组件脚本缺少登录前同意状态: ${snippet}`);
  }
}
if (!loginSheetMarkup.includes('disabled="{{loading || !agreed}}"')) {
  failures.push("登录组件未同意协议时必须禁用登录按钮");
}

const appJson = readText("miniprogram/app.json");
for (const page of ["pages/user-agreement/index", "pages/privacy-policy/index"]) {
  if (!appJson.includes(page)) {
    failures.push(`app.json 缺少协议页面注册: ${page}`);
  }
}
if (appJson.includes('"tabBar"')) {
  failures.push("app.json 不应使用原生 tabBar，请使用全页面 bottom-tab 组件");
}
if (!appJson.includes('"bottom-tab"')) {
  failures.push("app.json 缺少 bottom-tab 全局组件注册");
}

for (const file of [
  "miniprogram/pages/plan-search/index.wxml",
  "miniprogram/pages/floorplan-confirm/index.wxml",
  "miniprogram/pages/style-select/index.wxml",
  "miniprogram/pages/layout-confirm/index.wxml",
  "miniprogram/pages/render-wait/index.wxml",
  "miniprogram/pages/lead-submit/index.wxml",
  "miniprogram/pages/lead-success/index.wxml",
  "miniprogram/pages/task-list/index.wxml",
  "miniprogram/pages/task-detail/index.wxml",
  "miniprogram/pages/profile/index.wxml",
]) {
  if (!existsSync(join(root, file))) {
    continue;
  }

  if (!readText(file).includes("<bottom-tab")) {
    failures.push(`${file} 缺少全页面底部导航组件`);
  }
}

for (const page of [
  "miniprogram/pages/plan-search",
  "miniprogram/pages/floorplan-confirm",
  "miniprogram/pages/style-select",
  "miniprogram/pages/render-wait",
  "miniprogram/pages/render-result",
  "miniprogram/pages/task-list",
  "miniprogram/pages/task-detail",
  "miniprogram/pages/profile",
]) {
  const configPath = `${page}/index.json`;
  const scriptPath = `${page}/index.ts`;

  if (!existsSync(join(root, configPath)) || !existsSync(join(root, scriptPath))) {
    continue;
  }

  const pageConfig = readText(configPath);
  const pageScript = readText(scriptPath);

  if (!pageConfig.includes('"enablePullDownRefresh": true')) {
    failures.push(`${page} 必须开启下拉刷新配置`);
  }
  if (!pageScript.includes("onPullDownRefresh")) {
    failures.push(`${page} 必须实现下拉刷新生命周期`);
  }
  if (!pageScript.includes("wx.stopPullDownRefresh")) {
    failures.push(`${page} 下拉刷新结束后必须停止系统刷新动画`);
  }
}

const phoneBindMarkup = readText("miniprogram/pages/phone-bind/index.wxml");
const phoneBindScript = readText("miniprogram/pages/phone-bind/index.ts");
if (!phoneBindMarkup.includes('bindgetphonenumber="handleGetPhoneNumber"')) {
  failures.push("手机号绑定页缺少微信手机号授权事件绑定");
}
if (!phoneBindScript.includes("bindWechatPhone")) {
  failures.push("手机号绑定页脚本缺少微信手机号授权绑定接口调用");
}

const leadSubmitScript = readText("miniprogram/pages/lead-submit/index.ts");
if (leadSubmitScript.includes("13800000000")) {
  failures.push("咨询提交页脚本不应默认使用固定测试手机号");
}
for (const snippet of ["getLatestRenderJob", "getSelectedPlan", "jobId", "暂时无法找到渲染任务"]) {
  if (leadSubmitScript.includes(snippet)) {
    failures.push(`独立咨询提交页脚本不应依赖渲染上下文: ${snippet}`);
  }
}

const styleSelectScript = readText("miniprogram/pages/style-select/index.ts");
const styleSelectMarkup = readText("miniprogram/pages/style-select/index.wxml");
for (const snippet of ["displayName", "displayDescription"]) {
  if (styleSelectScript.includes(snippet) || styleSelectMarkup.includes(snippet)) {
    failures.push(`风格选择页不得用本地展示字段覆盖管理端模板字段: ${snippet}`);
  }
}
for (const snippet of ["{{item.name}}", "{{item.description}}"]) {
  if (!styleSelectMarkup.includes(snippet)) {
    failures.push(`风格选择页必须直接展示管理端模板字段: ${snippet}`);
  }
}
const miniappApiScript = readText("miniprogram/services/api.ts");
const floorplanConfirmMarkup = readText("miniprogram/pages/floorplan-confirm/index.wxml");
const floorplanConfirmScript = readText("miniprogram/pages/floorplan-confirm/index.ts");
const floorplanConfirmStyle = readText("miniprogram/pages/floorplan-confirm/index.wxss");
const floorplanConfirmConfig = readText("miniprogram/pages/floorplan-confirm/index.json");
const planViewer2dScript = readText("miniprogram/components/plan-viewer-2d/index.ts");
const planViewer2dMarkup = readText("miniprogram/components/plan-viewer-2d/index.wxml");
const planViewer2dStyle = readText("miniprogram/components/plan-viewer-2d/index.wxss");
const structureViewer3dScript = readText("miniprogram/components/structure-viewer-3d/index.ts");
const structureViewer3dMarkup = readText("miniprogram/components/structure-viewer-3d/index.wxml");
const structureViewer3dStyle = readText("miniprogram/components/structure-viewer-3d/index.wxss");
const floorplanGestureLib = readText("miniprogram/lib/floorplan/gesture.ts");
const floorplanParseLib = readText("miniprogram/lib/floorplan/parse.ts");
const floorplanPlanViewLib = readText("miniprogram/lib/floorplan/plan-view.ts");
const floorplanThreeSceneLib = readText("miniprogram/lib/floorplan/three-scene.ts");
const renderWaitMarkup = readText("miniprogram/pages/render-wait/index.wxml");
const renderWaitScript = readText("miniprogram/pages/render-wait/index.ts");
const renderWaitStyle = readText("miniprogram/pages/render-wait/index.wxss");
for (const snippet of ["forest-button", "next-step-button", "下一步"]) {
  if (!floorplanConfirmMarkup.includes(snippet)) {
    failures.push(`确认户型页下一步按钮缺少统一样式或文案: ${snippet}`);
  }
}
for (const className of ["back-action", "confirm-action"]) {
  if (new RegExp(`class="[^"]*\\b${className}\\b`).test(floorplanConfirmMarkup)) {
    failures.push(`确认户型页不应保留旧底部操作按钮: ${className}`);
  }
}
for (const snippet of ["showRoomNamePanel", "handleCloseRoomNamePanel"]) {
  if (!floorplanConfirmScript.includes(snippet)) {
    failures.push(`确认户型页缺少空间名称弹窗交互: ${snippet}`);
  }
}
for (const snippet of ["saveSelectedRoomNameOverrides", "room_id:", "name: room.name"]) {
  if (!floorplanConfirmScript.includes(snippet)) {
    failures.push(`确认户型页必须保存用户选择的空间命名: ${snippet}`);
  }
}
for (const snippet of [
  "结构调整仅用于效果图，不作为拆改或施工依据",
  'bind:walltap="handleWallTap"',
  'bind:wallmove="handleWallMove"',
  "handleUndo",
  "handleRedo",
  "handleRestoreOriginal",
  "handleDeleteWall",
]) {
  if (!floorplanConfirmMarkup.includes(snippet)) {
    failures.push(`确认户型页缺少墙体编辑交互或安全提示: ${snippet}`);
  }
}
for (const snippet of [
  "getWallEditCapabilities",
  "applyWallEdits",
  "applyWallEditOperationsLocally",
  "submitIdempotencyKey",
  "roomNameOverrides",
  "saveSelectedStructureSnapshot",
]) {
  if (!floorplanConfirmScript.includes(snippet)) {
    failures.push(`确认户型页缺少墙体编辑草稿或提交链路: ${snippet}`);
  }
}
for (const snippet of [
  "getWallEditCapabilities",
  "applyWallEdits",
  '"Idempotency-Key"',
  "/wall-edit-capabilities",
  "/wall-edits",
]) {
  if (!miniappApiScript.includes(snippet)) {
    failures.push(`小程序 API 服务缺少墙体编辑契约: ${snippet}`);
  }
}
for (const snippet of [
  "selectedRoomNameOverrides",
  "selectedStructureSnapshot",
  "selectedStyleTemplate",
  "saveSelectedRoomNameOverrides",
  "getSelectedRoomNameOverrides",
  "saveSelectedStructureSnapshot",
  "getSelectedStructureSnapshot",
  "saveSelectedStyleTemplate",
  "getSelectedStyleTemplate",
]) {
  if (!miniappApiScript.includes(snippet)) {
    failures.push(`小程序 API 存储缺少布局确认链路: ${snippet}`);
  }
}
for (const snippet of ["saveSelectedStyleTemplate", "/pages/layout-confirm/index"]) {
  if (!styleSelectScript.includes(snippet)) {
    failures.push(`风格选择页必须保存风格并进入布局确认页: ${snippet}`);
  }
}
if (styleSelectScript.includes("createRenderJob")) {
  failures.push("风格选择页不应直接创建渲染任务，应先进入户型布局确认页");
}
const layoutConfirmScriptPath = "miniprogram/pages/layout-confirm/index.ts";
if (existsSync(join(root, layoutConfirmScriptPath))) {
  const layoutConfirmScript = readText(layoutConfirmScriptPath);
  for (const snippet of [
    "getSelectedStructureSnapshot",
    "getStructureSnapshot",
    "getSelectedStyleTemplate",
    "getSelectedRoomNameOverrides",
    "/pages/render-space/index?snapshotId=",
  ]) {
    if (!layoutConfirmScript.includes(snippet)) {
      failures.push(`户型布局确认页应携参进入逐空间效果页: ${snippet}`);
    }
  }
  if (
    !layoutConfirmScript.includes("getSelectedRoomNameOverrides()") ||
    !layoutConfirmScript.includes("toLayoutPreview(structureSnapshot, overrides)")
  ) {
    failures.push("户型布局确认页生成家具布局时必须使用确认户型页保存的空间命名");
  }
  if (layoutConfirmScript.includes("createFloorplanSnapshot")) {
    failures.push("户型布局确认页不得按 plan_id 重新创建原始快照覆盖墙体编辑结果");
  }
}
const renderSpaceScriptPath = "miniprogram/pages/render-space/index.ts";
if (existsSync(join(root, renderSpaceScriptPath))) {
  const renderSpaceScript = readText(renderSpaceScriptPath);
  const renderSpaceMarkup = readText("miniprogram/pages/render-space/index.wxml");
  const renderSpaceStyles = readText("miniprogram/pages/render-space/index.wxss");
  const renderSpaceConfig = readText("miniprogram/pages/render-space/index.json");
  // 用户当前完整相机必须随 room_cameras 提交渲染。
  for (const snippet of [
    "buildSpaceCores",
    "room_cameras",
    "eye_height_mm",
    "fov_horizontal_deg",
    "fov_horizontal_deg: camera.fovHorizontalDeg",
    "handleCameraChange",
    "currentViewCameraSafe",
    "generateDefaultThumbnails",
    "snapshotView",
    "waitFurnitureSettled",
    "toThreeFurnitureItems",
  ]) {
    if (!renderSpaceScript.includes(snippet)) {
      failures.push(`逐空间效果页缺少机位选择渲染链路: ${snippet}`);
    }
  }
  // 当前逐空间页只使用平视出图机位，房间多边形用于相机边界约束。
  for (const snippet of [
    'camera-mode="interior"',
    'interior-camera="{{viewerCamera}}"',
    "structure-viewer-3d",
    "360° 空间预览",
    "strip-track",
    "thumbnailBatchActive",
    "item.defaultThumbnailUrl",
    "{{renderButtonText}}",
  ]) {
    if (!renderSpaceMarkup.includes(snippet)) {
      failures.push(`逐空间效果页缺少 3D 机位预览 UI: ${snippet}`);
    }
  }
  if (!renderSpaceMarkup.includes('src="{{item.defaultThumbnailUrl}}"')) {
    failures.push("逐空间效果页底部空间条必须固定绑定默认视角缩略图");
  }
  if (
    renderSpaceMarkup.includes('id="thumbnail-viewer"')
    || renderSpaceStyles.includes(".thumbnail-renderer-host")
    || renderSpaceScript.includes("thumbnailViewerActive")
    || renderSpaceScript.includes("thumbnailSceneData")
  ) {
    failures.push("默认视角缩略图必须复用主预览 Canvas，不得创建第二个真机 WebGL 上下文");
  }
  if (
    renderSpaceMarkup.includes("item.thumbnailUrl")
    || renderSpaceMarkup.includes("item.imageUrl")
    || renderSpaceScript.includes("spaceThumbnailUrl")
  ) {
    failures.push("逐空间效果页底部缩略图不得从最终效果图派生");
  }
  for (const forbidden of [
    "hero-info",
    "hero-copy",
    "room-title",
    "room-sub",
    "camera-hint",
    "failure-hint",
    "counter-badge",
    "activePosition",
    "cameraHint",
    "styleName",
  ]) {
    if (
      renderSpaceScript.includes(forbidden)
      || renderSpaceMarkup.includes(forbidden)
      || renderSpaceStyles.includes(forbidden)
    ) {
      failures.push(`逐空间效果页不应保留占用预览高度的空间信息层: ${forbidden}`);
    }
  }
  const singleScreenStyleContracts = [
    {
      label: "页面根容器",
      block: renderSpaceStyles.match(/\.space-page\s*\{[\s\S]*?\n\}/)?.[0] ?? "",
      snippets: ["height: 100vh;", "min-height: 0;", "overflow: hidden;"],
    },
    {
      label: "预览区容器",
      block: renderSpaceStyles.match(/\.hero-wrap\s*\{[\s\S]*?\n\}/)?.[0] ?? "",
      snippets: ["flex: 1 1 0;", "min-height: 0;", "overflow: hidden;"],
    },
    {
      label: "主预览",
      block: renderSpaceStyles.match(/\.stage\s*\{[\s\S]*?\n\}/)?.[0] ?? "",
      snippets: ["flex: 1 1 0;", "min-height: 0;", "width: 100%;"],
    },
    {
      label: "底部操作区",
      block: renderSpaceStyles.match(/\.room-strip\s*\{[\s\S]*?\n\}/)?.[0] ?? "",
      snippets: [
        "flex-shrink: 0;",
        "overflow: hidden;",
        "env(safe-area-inset-bottom)",
      ],
    },
  ];
  for (const contract of singleScreenStyleContracts) {
    for (const snippet of contract.snippets) {
      if (!contract.block.includes(snippet)) {
        failures.push(`逐空间效果页${contract.label}缺少首屏自适应布局: ${snippet}`);
      }
    }
  }
  if (
    renderSpaceScript.includes("stageHeightPx")
    || renderSpaceScript.includes("stageWidthPx")
    || renderSpaceMarkup.includes("stageHeightPx")
    || renderSpaceMarkup.includes("stageWidthPx")
  ) {
    failures.push("逐空间效果页不应使用固定 3:4 高度挤出渲染按钮");
  }
  for (const forbidden of [
    "推荐默认视角",
    "restoreDefaultCamera",
    "defaultViewSelected",
    "handleUseDefaultCamera",
    "isDefaultCameraSelected",
  ]) {
    if (renderSpaceScript.includes(forbidden) || renderSpaceMarkup.includes(forbidden)) {
      failures.push(`逐空间效果页不应保留独立默认视角卡片状态: ${forbidden}`);
    }
  }
  // 渲染按钮状态文案(空闲/渲染中/当前相机重渲)
  for (const snippet of ["渲染当前视角", "重新渲染", "渲染中…"]) {
    if (!renderSpaceScript.includes(snippet)) {
      failures.push(`逐空间效果页缺少渲染按钮状态文案: ${snippet}`);
    }
  }
  for (const snippet of [
    "getTodayQuota",
    "isSameJobRetry",
    "showRenderChargeConfirm",
    "reverseRenderJobQuota",
  ]) {
    if (!renderSpaceScript.includes(snippet)) {
      failures.push(`逐空间效果页缺少按空间计费闭环: ${snippet}`);
    }
  }
  for (const forbidden of [
    "availableStageHeight",
    "handleMoveCamera",
    "camera-controls",
    "camera-key-forward",
    "camera-key-backward",
  ]) {
    if (renderSpaceScript.includes(forbidden) || renderSpaceMarkup.includes(forbidden)) {
      failures.push(`逐空间效果页不应保留前后左右方向按钮: ${forbidden}`);
    }
  }
  if (
    renderSpaceScript.includes("viewerFovHorizontalDeg")
    || renderSpaceMarkup.includes("interior-fov-horizontal-deg")
  ) {
    failures.push("逐空间效果页不应复制 UserCamera 的 FOV 到独立页面状态或组件属性");
  }
  if (structureViewer3dScript.includes("interiorFovHorizontalDeg")) {
    failures.push("3D 室内预览不应保留独立 FOV 属性，UserCamera 必须是唯一 FOV 来源");
  }
  for (const snippet of [
    "今日剩余空间渲染 {{quota.remaining}}/{{quota.daily_limit}} 次",
    "每个空间每次渲染扣 1 次",
    "同任务失败重试不扣",
  ]) {
    if (!renderSpaceMarkup.includes(snippet)) {
      failures.push(`逐空间效果页缺少额度说明: ${snippet}`);
    }
  }
  if (
    !renderSpaceConfig.includes("structure-viewer-3d")
    || !renderSpaceConfig.includes('"navigationStyle": "custom"')
    || !renderSpaceConfig.includes('"disableScroll": true')
  ) {
    failures.push("逐空间效果页需注册 3D 组件、使用自定义导航并禁用纵向滚动");
  }
}
for (const snippet of ["createFloorplanSnapshot", "structure_snapshot", "rooms: []"]) {
  if (!floorplanConfirmScript.includes(snippet)) {
    failures.push(`确认户型页必须使用后端户型结构数据: ${snippet}`);
  }
}
for (const snippet of [
  "onShow()",
  "this.data.plan",
  "getEditState(this).sourceSnapshot",
  "void this.loadStructure(this.data.plan)",
]) {
  if (!floorplanConfirmScript.includes(snippet)) {
    failures.push(`确认户型页显示时必须保留当前草稿并按需加载后端 mesh 数据: ${snippet}`);
  }
}
for (const snippet of ["plan-viewer-2d", "structure-viewer-3d"]) {
  if (!floorplanConfirmConfig.includes(snippet) || !floorplanConfirmMarkup.includes(snippet)) {
    failures.push(`确认户型页必须注册并使用视图组件: ${snippet}`);
  }
}
for (const snippet of [
  "startSingleFingerRotation",
  "startPinchZoom",
  "updatePinchZoom",
  "CANVAS_LONG_PRESS_MS",
  "TOUCH_ROTATION_SENSITIVITY",
  "THREE_TOUCH_PITCH_SENSITIVITY",
  "toCanvasTransformStyle",
]) {
  if (!floorplanGestureLib.includes(snippet)) {
    failures.push(`户型视图手势库缺少触摸旋转缩放交互: ${snippet}`);
  }
}
for (const snippet of [
  "handleViewportTouchStart",
  "handleViewportTouchMove",
  "handleViewportTouchEnd",
  "toCanvasTransformStyle",
  "scalechange",
  "roomtap",
  "walltap",
  "wallmove",
]) {
  if (!planViewer2dScript.includes(snippet)) {
    failures.push(`2D 户型组件缺少触摸旋转缩放交互: ${snippet}`);
  }
}
for (const snippet of [
  "wall-hit-target",
  "selectedWallId",
  "handleWallTouchStart",
  "handleWallTouchMove",
  "handleWallTouchEnd",
]) {
  if (!planViewer2dScript.includes(snippet) && !planViewer2dMarkup.includes(snippet)) {
    failures.push(`2D 户型组件缺少墙体独立命中或拖动能力: ${snippet}`);
  }
}
for (const snippet of ["wall-line-selected", "wall-line-invalid", "wall-hit-target"]) {
  if (!planViewer2dStyle.includes(snippet)) {
    failures.push(`2D 户型组件缺少墙体编辑状态样式: ${snippet}`);
  }
}
for (const snippet of [
  "handleViewportTouchStart",
  "handleViewportTouchMove",
  "handleViewportTouchEnd",
  "horizontalFovForOpticalScale",
  "opticalScaleForHorizontalFov",
  "updateThreeRotation",
  "THREE_TOUCH_PITCH_SENSITIVITY",
  "scalechange",
  "THUMB_EXPORT_HEIGHT = 960",
]) {
  if (!structureViewer3dScript.includes(snippet)) {
    failures.push(`3D 结构组件缺少触摸旋转缩放交互: ${snippet}`);
  }
}
for (const snippet of [
  "wx.canvasToTempFilePath({",
  "}, this);",
  'canvas.toDataURL("image/jpeg", 0.9)',
  'writeFileSync(',
]) {
  if (!structureViewer3dScript.includes(snippet)) {
    failures.push(`3D 结构组件缺少真机 Canvas 缩略图导出保障: ${snippet}`);
  }
}
for (const snippet of ["rotationBaseX", "rotationBaseY", "deltaY"]) {
  if (!structureViewer3dScript.includes(snippet)) {
    failures.push(`3D 结构组件必须支持多角度旋转: ${snippet}`);
  }
}
for (const [viewerFile, viewerMarkup] of [
  ["miniprogram/components/plan-viewer-2d/index.wxml", planViewer2dMarkup],
  ["miniprogram/components/structure-viewer-3d/index.wxml", structureViewer3dMarkup],
]) {
  for (const snippet of [
    'bindtouchstart="handleViewportTouchStart"',
    'catchtouchmove="handleViewportTouchMove"',
    'bindtouchend="handleViewportTouchEnd"',
    'bindtouchcancel="handleViewportTouchEnd"',
  ]) {
    if (!viewerMarkup.includes(snippet)) {
      failures.push(`${viewerFile} 缺少触摸手势绑定: ${snippet}`);
    }
  }
}
for (const snippet of ["canvas-toolbar", "handleZoomIn", "handleZoomOut", "handleRotateLeft", "handleRotateRight"]) {
  if (
    floorplanConfirmMarkup.includes(snippet) ||
    floorplanConfirmScript.includes(snippet) ||
    planViewer2dScript.includes(snippet) ||
    structureViewer3dScript.includes(snippet)
  ) {
    failures.push(`确认户型页不应保留按钮式旋转缩放控件: ${snippet}`);
  }
}
for (const snippet of ["threejs-miniprogram", "createScopedThreejs", "renderThreeStructure"]) {
  if (!structureViewer3dScript.includes(snippet)) {
    failures.push(`3D 结构组件缺少 Three.js 结构视图接入: ${snippet}`);
  }
}
for (const snippet of ["detached", "disposeRuntime", "disposeModelResources", "renderer.dispose()"]) {
  if (!structureViewer3dScript.includes(snippet)) {
    failures.push(`3D 结构组件必须在销毁时释放 WebGL 资源: ${snippet}`);
  }
}
for (const snippet of ['type="webgl"', 'id="structure-webgl"', "structure-webgl"]) {
  if (!structureViewer3dMarkup.includes(snippet) && !structureViewer3dStyle.includes(snippet)) {
    failures.push(`3D 结构组件缺少 WebGL 3D 视图: ${snippet}`);
  }
}
const structureStageStyleMatch = structureViewer3dStyle.match(/\.structure-stage\s*\{[\s\S]*?\n\}/);
if (!structureStageStyleMatch) {
  failures.push("3D 结构组件缺少 3D 全屏展示容器样式: .structure-stage");
} else {
  // 组件铺满宿主,页面各自决定展示区尺寸(户型页全屏 wrap / 效果页大图区)
  for (const snippet of [
    "width: 100%;",
    "height: 100%;",
    "padding: 0;",
    "overflow: hidden;",
  ]) {
    if (!structureStageStyleMatch[0].includes(snippet)) {
      failures.push(`3D 结构组件未铺满宿主容器: ${snippet}`);
    }
  }
}
const threeStageWrapMatch = floorplanConfirmStyle.match(/\.three-stage-wrap\s*\{[\s\S]*?\n\}/);
if (!threeStageWrapMatch) {
  failures.push("确认户型页缺少 3D 全屏展示容器样式: .three-stage-wrap");
} else {
  for (const snippet of ["height: calc(100vh - 560rpx);", "min-height: 760rpx;"]) {
    if (!threeStageWrapMatch[0].includes(snippet)) {
      failures.push(`确认户型页 3D 展示区未铺满可用区域: ${snippet}`);
    }
  }
}
const structureWebglStyleMatch = structureViewer3dStyle.match(/\.structure-webgl\s*\{[\s\S]*?\n\}/);
if (!structureWebglStyleMatch) {
  failures.push("3D 结构组件缺少 3D WebGL canvas 样式: .structure-webgl");
} else {
  for (const snippet of [
    "width: 100%;",
    "height: 100%;",
    "background: transparent;",
    "box-shadow: none;",
  ]) {
    if (!structureWebglStyleMatch[0].includes(snippet)) {
      failures.push(`3D 结构组件画布不应保留小预览底色或阴影: ${snippet}`);
    }
  }
}
for (const snippet of ["roomContour", "toRoomPoints", "toWallPoints", "toOpeningPoints"]) {
  if (!floorplanParseLib.includes(snippet)) {
    failures.push(`户型解析库必须用后端 mesh 几何构造户型图: ${snippet}`);
  }
}
for (const snippet of [
  "styleText",
  "buildGeometryBounds",
  "toWallSegments",
  "toOpeningSegments",
  "toStructureElements",
  "toConfirmStructure",
]) {
  if (!floorplanPlanViewLib.includes(snippet)) {
    failures.push(`户型 2D 视图库必须展示后端 mesh 结构构件: ${snippet}`);
  }
}
for (const snippet of ["toThreeSceneData", "buildStructureModelGroup"]) {
  if (!floorplanThreeSceneLib.includes(snippet)) {
    failures.push(`户型 3D 场景库必须由后端 mesh 构建模型: ${snippet}`);
  }
}
for (const snippet of [
  "wallSegments",
  "openingSegments",
  "structureElements",
  "toConfirmStructure",
  "toThreeSceneData",
]) {
  if (!floorplanConfirmScript.includes(snippet)) {
    failures.push(`确认户型页必须装配后端 mesh 结构构件: ${snippet}`);
  }
}
for (const snippet of ["wall-line", "opening-line", "structure-element"]) {
  if (!planViewer2dMarkup.includes(snippet) && !planViewer2dStyle.includes(snippet)) {
    failures.push(`2D 户型组件结构图层缺少样式或标记: ${snippet}`);
  }
}
if (floorplanConfirmMarkup.includes("structure-room") || structureViewer3dMarkup.includes("structure-room")) {
  failures.push("确认户型页 3D 视图不应只渲染平面 structure-room");
}
for (const snippet of ["DEFAULT_ROOMS", "cloneRooms", "8.83㎡", "29.50㎡", "layoutClass"]) {
  if (floorplanConfirmScript.includes(snippet)) {
    failures.push(`确认户型页脚本不应保留静态空间数据: ${snippet}`);
  }
}
for (const snippet of [
  "getWaitStatusTitle",
  "getWaitStatusDetail",
  "getStageProgressStyle",
  "progressStatusText",
  "stageProgressStyle",
  "renderedSceneCountText",
]) {
  if (!renderWaitScript.includes(snippet)) {
    failures.push(`生成中页必须用状态和阶段进度替代百分比: ${snippet}`);
  }
}
for (const snippet of [
  "hero-title-row",
  "title-spark",
  "status-orbit",
  "orbit-point",
  "status-orb",
  "status-icon",
  "status-title",
  "orb-divider",
  "status-subtitle",
  "stage-flow",
  "stage-progress-track",
  "stage-progress-fill",
  "stage-steps",
  "stage-step",
  "stage-node",
  "stage-check",
  "status-card",
  "status-card-icon",
  "stage-summary",
  "wait-refresh-button",
]) {
  if (!renderWaitMarkup.includes(snippet) && !renderWaitStyle.includes(snippet)) {
    failures.push(`生成中页缺少无百分比进度 UI: ${snippet}`);
  }
}
const renderWaitStyleBlocks = [
  {
    selector: ".wait-page",
    snippets: [
      "padding: 70rpx 0 calc(190rpx + env(safe-area-inset-bottom));",
      "background: radial-gradient(circle at 50% 18%, rgba(245, 232, 206, 0.82) 0%, rgba(251, 250, 247, 0) 43%), linear-gradient(180deg, #fbfaf7 0%, #f1f0e8 100%);",
    ],
  },
  {
    selector: ".wait-title",
    snippets: [
      "font-family: \"Songti SC\", \"STSong\", serif;",
      "font-size: 46rpx;",
      "color: #0c4b35;",
    ],
  },
  {
    selector: ".status-orbit",
    snippets: [
      "width: 460rpx;",
      "height: 460rpx;",
      "margin: 48rpx auto 0;",
    ],
  },
  {
    selector: ".status-orb",
    snippets: [
      "width: 356rpx;",
      "height: 356rpx;",
      "border-radius: 50%;",
    ],
  },
  {
    selector: ".stage-flow",
    snippets: [
      "width: 616rpx;",
      "margin: 48rpx auto 0;",
    ],
  },
  {
    selector: ".status-card",
    snippets: [
      "width: calc(100vw - 112rpx);",
      "min-height: 168rpx;",
      "margin: 56rpx auto 0;",
    ],
  },
  {
    selector: ".wait-refresh-button",
    snippets: [
      "width: 510rpx;",
      "height: 72rpx;",
      "margin: 46rpx auto 0;",
    ],
  },
];
for (const { selector, snippets } of renderWaitStyleBlocks) {
  const escapedSelector = selector.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  const styleMatch = renderWaitStyle.match(new RegExp(`${escapedSelector}\\s*\\{[\\s\\S]*?\\n\\}`));
  if (!styleMatch) {
    failures.push(`生成中页缺少目标效果图样式块: ${selector}`);
    continue;
  }

  for (const snippet of snippets) {
    if (!styleMatch[0].includes(snippet)) {
      failures.push(`生成中页 ${selector} 与效果图比例不一致: ${snippet}`);
    }
  }
}
for (const snippet of [
  "progressPercent",
  "progressPercentVisible",
  "progressPrimaryText",
  "progress-number",
  "progress-ring",
  "{{progressPercent}}",
  "getProgressPrimaryText",
  "isProgressPercentVisible",
  "getRenderJobStatusText",
  "stage-item",
  "stage-status",
  "排队中",
]) {
  if (
    renderWaitMarkup.includes(snippet) ||
    renderWaitScript.includes(snippet) ||
    renderWaitStyle.includes(snippet)
  ) {
    failures.push(`生成中页不应显示百分比或排队状态旧 UI: ${snippet}`);
  }
}
for (const snippet of ['return "客厅";', 'currentSpace: "客厅"']) {
  if (renderWaitScript.includes(snippet)) {
    failures.push(`生成中页不应把未知渲染空间默认成客厅: ${snippet}`);
  }
}
const namePanelStyleMatch = floorplanConfirmStyle.match(/\.name-panel\s*\{[\s\S]*?\n\}/);
if (!namePanelStyleMatch) {
  failures.push("确认户型页缺少空间名称弹窗样式: .name-panel");
} else {
  for (const snippet of [
    "bottom: 0;",
    "left: 0;",
    "right: 0;",
    "border-radius: 28rpx 28rpx 0 0;",
  ]) {
    if (!namePanelStyleMatch[0].includes(snippet)) {
      failures.push(`确认户型页空间名称弹窗未贴底: ${snippet}`);
    }
  }
}
const panelCloseStyleMatch = floorplanConfirmStyle.match(/\.panel-close\s*\{[\s\S]*?\n\}/);
if (!panelCloseStyleMatch) {
  failures.push("确认户型页缺少空间名称弹窗关闭按钮样式: .panel-close");
} else {
  for (const snippet of [
    "position: absolute;",
    "top: 22rpx;",
    "right: 24rpx;",
    "width: 44rpx;",
    "height: 28rpx;",
    "background: #f2f3f1;",
    "border-radius: 999rpx;",
  ]) {
    if (!panelCloseStyleMatch[0].includes(snippet)) {
      failures.push(`确认户型页关闭按钮未使用胶囊样式: ${snippet}`);
    }
  }
}
const panelCloseIconStyleMatch = floorplanConfirmStyle.match(/\.panel-close-icon\s*\{[\s\S]*?\n\}/);
if (!panelCloseIconStyleMatch) {
  failures.push("确认户型页缺少空间名称弹窗关闭图标样式: .panel-close-icon");
} else {
  for (const snippet of ["font-size: 18rpx;", "font-weight: 700;"]) {
    if (!panelCloseIconStyleMatch[0].includes(snippet)) {
      failures.push(`确认户型页关闭图标样式不符合胶囊按钮: ${snippet}`);
    }
  }
}
const apiServiceScript = readText("miniprogram/services/api.ts");
for (const snippet of [
  "今日免费生成次数已用完，请明天再试。",
  "服务暂时不可用，请稍后再试。",
]) {
  if (!apiServiceScript.includes(snippet)) {
    failures.push(`小程序 API 错误提示缺少用户友好文案: ${snippet}`);
  }
}
if (apiServiceScript.includes("接口请求失败（")) {
  failures.push("小程序 API 错误提示不应直接展示状态码式系统错误");
}
const subscribeMessageScriptPath = "miniprogram/services/subscribe-message.ts";
if (!existsSync(join(root, subscribeMessageScriptPath))) {
  failures.push("小程序缺少订阅消息授权封装");
} else {
  const subscribeMessageScript = readText(subscribeMessageScriptPath);
  if (!subscribeMessageScript.includes("wx.requestSubscribeMessage")) {
    failures.push("订阅消息授权封装缺少 wx.requestSubscribeMessage");
  }
}
// 渲染结果页的分享按钮与底部导航已在 3675f7c 有意移除；
// 若未来恢复 onShareAppMessage，仍然约束分享路径与敏感信息。
const renderResultScript = readText("miniprogram/pages/render-result/index.ts");
const shareFunctionMatch = renderResultScript.match(/onShareAppMessage\(\)[\s\S]*?return\s*\{[\s\S]*?\};/);
if (shareFunctionMatch) {
  if (!shareFunctionMatch[0].includes('path: "/pages/plan-search/index"')) {
    failures.push("渲染结果页分享路径必须固定为首页");
  }
  for (const snippet of ["jobId", "user_id", "openid", "session_token"]) {
    if (shareFunctionMatch[0].includes(snippet)) {
      failures.push(`渲染结果页分享函数不应包含敏感路径或身份片段: ${snippet}`);
    }
  }
}
const subscribeMessageScript = existsSync(join(root, subscribeMessageScriptPath))
  ? readText(subscribeMessageScriptPath)
  : "";
if (
  subscribeMessageScript &&
  (!subscribeMessageScript.includes("complete()") ||
    subscribeMessageScript.includes("reject("))
) {
  failures.push("订阅消息授权封装必须使用 complete() 容错且不向业务流程抛出拒绝");
}

if (failures.length > 0) {
  console.error("小程序 UI 契约验证失败:");
  for (const failure of failures) {
    console.error(`- ${failure}`);
  }
  process.exit(1);
}

console.log("小程序 UI 契约验证通过");
