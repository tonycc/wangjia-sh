import { existsSync, readFileSync, readdirSync, statSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const projectRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const repoRoot = path.resolve(projectRoot, "../..");
const projectConfigPath = path.join(projectRoot, "project.config.json");
const projectConfig = JSON.parse(readFileSync(projectConfigPath, "utf8"));
const miniprogramRoot = path.join(projectRoot, projectConfig.miniprogramRoot ?? "miniprogram");
const appJsonPath = path.join(miniprogramRoot, "app.json");
const appJson = JSON.parse(readFileSync(appJsonPath, "utf8"));
const envConfigPath = path.join(miniprogramRoot, "config/env.ts");
const apiServicePath = path.join(miniprogramRoot, "services/api.ts");
const sessionServicePath = path.join(miniprogramRoot, "services/session.ts");
const subscribeMessageServicePath = path.join(
  miniprogramRoot,
  "services/subscribe-message.ts",
);

const compilerPlugins = Array.isArray(projectConfig.setting?.useCompilerPlugins)
  ? projectConfig.setting.useCompilerPlugins
  : [];
const hasTypescriptCompiler = compilerPlugins.includes("typescript");
const hasRuntimeDependencies = existsSync(path.join(projectRoot, "package.json")) &&
  Object.keys(JSON.parse(readFileSync(path.join(projectRoot, "package.json"), "utf8")).dependencies ?? {}).length > 0;
const errors = [];
const expectedPages = [
  "pages/home/index",
  "pages/user-agreement/index",
  "pages/privacy-policy/index",
  "pages/phone-bind/index",
  "pages/plan-search/index",
  "pages/floorplan-confirm/index",
  "pages/style-select/index",
  "pages/layout-confirm/index",
  "pages/render-wait/index",
  "pages/render-result/index",
  "pages/render-space/index",
  "pages/render-space-plan/index",
  "pages/case-detail/index",
  "pages/task-list/index",
  "pages/task-detail/index",
  "pages/profile/index",
  "pages/lead-submit/index",
  "pages/lead-success/index",
];
const publicPages = [
  "pages/user-agreement/index",
  "pages/privacy-policy/index",
  "pages/phone-bind/index",
  "pages/profile/index",
];
const protectedPages = [
  "pages/home/index",
  "pages/plan-search/index",
  "pages/floorplan-confirm/index",
  "pages/style-select/index",
  "pages/layout-confirm/index",
  "pages/render-wait/index",
  "pages/render-result/index",
  "pages/render-space/index",
  "pages/render-space-plan/index",
  "pages/case-detail/index",
  "pages/lead-submit/index",
  "pages/lead-success/index",
  "pages/task-list/index",
  "pages/task-detail/index",
];
const requiredPages = [
  "pages/task-list/index",
  "pages/task-detail/index",
  "pages/lead-success/index",
];
const releaseChecklistPath = path.join(
  repoRoot,
  "docs/runbooks/wechat-miniapp-release-checklist.md",
);
const bottomTabPages = [
  "pages/home/index",
  "pages/plan-search/index",
  "pages/floorplan-confirm/index",
  "pages/style-select/index",
  "pages/layout-confirm/index",
  "pages/render-wait/index",
  "pages/lead-submit/index",
  "pages/lead-success/index",
  "pages/task-list/index",
  "pages/task-detail/index",
  "pages/profile/index",
];
const allowedTabIconExtensions = new Set([".png", ".jpg", ".jpeg"]);
const bottomTabComponentPath = path.join(miniprogramRoot, "components/bottom-tab/index");
const tabIconPaths = [
  "assets/tabbar/home.png",
  "assets/tabbar/home-active.png",
  "assets/tabbar/tasks.png",
  "assets/tabbar/tasks-active.png",
  "assets/tabbar/profile.png",
  "assets/tabbar/profile-active.png",
];
const maxMediaBytes = 200 * 1024;
const mediaExtensions = new Set([
  ".aac",
  ".gif",
  ".jpeg",
  ".jpg",
  ".m4a",
  ".mp3",
  ".mp4",
  ".png",
  ".wav",
  ".webp",
]);
const productionPackageIgnores = [
  { value: "assets/images/login-hero.jpg", type: "file" },
  { value: "pages/model-spike", type: "folder" },
  { value: "pages/model-orient", type: "folder" },
];

function readText(filePath) {
  return readFileSync(filePath, "utf8");
}

function sourceFilesUnder(directory) {
  const files = [];
  for (const entry of readdirSync(directory, { withFileTypes: true })) {
    const entryPath = path.join(directory, entry.name);
    if (entry.isDirectory()) {
      files.push(...sourceFilesUnder(entryPath));
    } else if (entry.isFile() && entry.name.endsWith(".ts")) {
      files.push(entryPath);
    }
  }
  return files;
}

function filesUnder(directory) {
  const files = [];
  for (const entry of readdirSync(directory, { withFileTypes: true })) {
    const entryPath = path.join(directory, entry.name);
    if (entry.isDirectory()) {
      files.push(...filesUnder(entryPath));
    } else if (entry.isFile()) {
      files.push(entryPath);
    }
  }
  return files;
}

function assertNoSensitiveSnippets(label, source) {
  for (const snippet of ["AppSecret", "真实密钥", "13800000000", "mock-session:", "wechat-session:"]) {
    if (source.includes(snippet)) {
      errors.push(`${label}: 不应包含敏感信息或固定测试数据 ${snippet}`);
    }
  }
}

for (const mediaPath of filesUnder(miniprogramRoot)) {
  if (!mediaExtensions.has(path.extname(mediaPath).toLowerCase())) {
    continue;
  }
  const mediaBytes = statSync(mediaPath).size;
  if (mediaBytes > maxMediaBytes) {
    errors.push(
      `${path.relative(miniprogramRoot, mediaPath)}: 图片或音频资源不得超过 200 KB（当前 ${mediaBytes} bytes）`,
    );
  }
}

const packageIgnores = Array.isArray(projectConfig.packOptions?.ignore)
  ? projectConfig.packOptions.ignore
  : [];
for (const requiredIgnore of productionPackageIgnores) {
  const isIgnored = packageIgnores.some((entry) =>
    entry?.value === requiredIgnore.value && entry?.type === requiredIgnore.type
  );
  if (!isIgnored) {
    errors.push(
      `project.config.json: 生产包必须忽略 ${requiredIgnore.type} ${requiredIgnore.value}，避免未使用资源占用主包`,
    );
  }
}

// 微信小程序编译器会原样保留 CommonJS require 路径，不保证像 TypeScript/Node
// 一样把目录导入补成 /index。目录省略写法会让页面脚本在 Page 注册前加载失败，
// 最终只显示一个无任何内容的空白页。
for (const sourcePath of sourceFilesUnder(miniprogramRoot)) {
  const source = readText(sourcePath);
  const importPattern = /(?:from\s+|import\s*)["'](\.[^"']+)["']/g;
  for (const match of source.matchAll(importPattern)) {
    const importTarget = path.resolve(path.dirname(sourcePath), match[1]);
    if (existsSync(importTarget) && statSync(importTarget).isDirectory()) {
      const label = path.relative(miniprogramRoot, sourcePath);
      errors.push(`${label}: 小程序不支持省略 /index 的目录导入 ${match[1]}`);
    }
  }
}

const actualPages = appJson.pages ?? [];
if (actualPages.length !== expectedPages.length) {
  errors.push("app.json 页面数量与微信端发布清单不一致");
}
for (const page of expectedPages) {
  if (!actualPages.includes(page)) {
    errors.push(`app.json 缺少页面注册: ${page}`);
  }
}
for (const page of actualPages) {
  if (!expectedPages.includes(page)) {
    errors.push(`app.json 包含未纳入发布清单的页面: ${page}`);
  }
  if (!protectedPages.includes(page) && !publicPages.includes(page)) {
    errors.push(`${page}: 未纳入受保护页面或公开页面白名单`);
  }
}

if (!Array.isArray(appJson.requiredPrivateInfos) ||
    !appJson.requiredPrivateInfos.includes("getFuzzyLocation")) {
  errors.push("app.json: 户型城市定位必须声明 requiredPrivateInfos.getFuzzyLocation");
}

if (!existsSync(releaseChecklistPath)) {
  errors.push("缺少微信端发布检查手册: docs/runbooks/wechat-miniapp-release-checklist.md");
}

for (const page of appJson.pages ?? []) {
  const pagePath = path.join(miniprogramRoot, page);
  const jsExists = existsSync(`${pagePath}.js`);
  const tsExists = existsSync(`${pagePath}.ts`);

  if (!jsExists && !tsExists) {
    errors.push(`${page}: 缺少 .js 或 .ts 页面入口文件`);
  }

  if (!jsExists && tsExists && !hasTypescriptCompiler) {
    errors.push(`${page}: 只有 .ts 页面入口，但 project.config.json 未启用 typescript 编译插件`);
  }
}

const appJsExists = existsSync(path.join(miniprogramRoot, "app.js"));
const appTsExists = existsSync(path.join(miniprogramRoot, "app.ts"));

if (!appJsExists && appTsExists && !hasTypescriptCompiler) {
  errors.push("app.ts: 只有 .ts 小程序入口，但 project.config.json 未启用 typescript 编译插件");
}

if (hasRuntimeDependencies) {
  const npmRelations = Array.isArray(projectConfig.setting?.packNpmRelationList)
    ? projectConfig.setting.packNpmRelationList
    : [];
  const hasRootNpmRelation = npmRelations.some((relation) =>
    relation?.packageJsonPath === "./package.json" &&
      relation?.miniprogramNpmDistDir === "./miniprogram"
  );

  if (projectConfig.setting?.packNpmManually !== true || !hasRootNpmRelation) {
    errors.push(
      "project.config.json: 小程序运行时依赖位于项目根目录时必须启用手动 npm 构建映射",
    );
  }
}

if (!existsSync(envConfigPath)) {
  errors.push("config/env.ts: 缺少小程序环境配置文件");
} else {
  const envConfig = readText(envConfigPath);
  for (const field of [
    "apiBaseUrl",
    "pollingIntervalMs",
    "renderWaitBudgetMs",
    "subscribeMessageEnabled",
    "subscribeMessageTemplateRenderDone",
  ]) {
    if (!envConfig.includes(field)) {
      errors.push(`config/env.ts: 缺少环境配置字段 ${field}`);
    }
  }
}

assertNoSensitiveSnippets("project.config.json", readText(projectConfigPath));
assertNoSensitiveSnippets("app.json", readText(appJsonPath));
if (existsSync(envConfigPath)) {
  assertNoSensitiveSnippets("config/env.ts", readText(envConfigPath));
}
if (existsSync(apiServicePath)) {
  assertNoSensitiveSnippets("services/api.ts", readText(apiServicePath));
}
if (existsSync(subscribeMessageServicePath)) {
  assertNoSensitiveSnippets("services/subscribe-message.ts", readText(subscribeMessageServicePath));
}

if (!existsSync(subscribeMessageServicePath)) {
  errors.push("services/subscribe-message.ts: 缺少订阅消息授权封装");
}

if (existsSync(apiServicePath)) {
  const apiService = readText(apiServicePath);
  if (apiService.includes("http://127.0.0.1:8000")) {
    errors.push("services/api.ts: 不应硬编码 API base URL，请使用 config/env.ts");
  }
}

if (existsSync(sessionServicePath)) {
  const sessionService = readText(sessionServicePath);
  if (!sessionService.includes("phone_bound: Boolean(phone) || session.phone_bound")) {
    errors.push("services/session.ts: 绑定手机号后必须同步更新 phone_bound，避免守卫跳回绑定页");
  }
}

// 5f8d5f2 起登录改为 login-sheet 按需弹层，不再要求每个受保护页面调用页面级守卫；
// 改为约束核心入口页必须接入 login-sheet 并感知会话状态。
for (const page of ["pages/home/index", "pages/task-list/index"]) {
  const pageScriptPath = path.join(miniprogramRoot, `${page}.ts`);
  const pageMarkupPath = path.join(miniprogramRoot, `${page}.wxml`);

  if (existsSync(pageScriptPath) && !readText(pageScriptPath).includes("getSession")) {
    errors.push(`${page}.ts: 缺少会话状态检查（getSession）`);
  }
  if (existsSync(pageMarkupPath) && !readText(pageMarkupPath).includes("<login-sheet")) {
    errors.push(`${page}.wxml: 缺少 login-sheet 登录弹层接入`);
  }
}

for (const page of requiredPages) {
  if (!appJson.pages?.includes(page)) {
    errors.push(`app.json 缺少页面注册: ${page}`);
  }
}

if (appJson.tabBar) {
  errors.push("app.json 不应使用原生 tabBar，请使用 components/bottom-tab 覆盖所有业务页");
}

if (appJson.usingComponents?.["bottom-tab"] !== "/components/bottom-tab/index") {
  errors.push("app.json 缺少全局 bottom-tab 组件注册");
}

for (const extension of [".json", ".ts", ".wxml", ".wxss"]) {
  if (!existsSync(`${bottomTabComponentPath}${extension}`)) {
    errors.push(`components/bottom-tab/index${extension}: 缺少底部导航组件文件`);
  }
}

for (const page of bottomTabPages) {
  const pageMarkupPath = path.join(miniprogramRoot, `${page}.wxml`);
  if (!existsSync(pageMarkupPath)) {
    continue;
  }

  const pageMarkup = readText(pageMarkupPath);
  if (!pageMarkup.includes("<bottom-tab")) {
    errors.push(`${page}.wxml: 缺少全页面底部导航组件`);
  }
}

for (const icon of tabIconPaths) {
  const iconPath = path.join(miniprogramRoot, icon);
  if (!existsSync(iconPath)) {
    errors.push(`bottom-tab 图标不存在: ${icon}`);
  }

  const extension = path.extname(icon).toLowerCase();
  if (!allowedTabIconExtensions.has(extension)) {
    errors.push(`bottom-tab 图标格式不支持: ${icon}，仅支持 .png、.jpg、.jpeg`);
  }
}

if (errors.length > 0) {
  console.error("微信小程序项目配置校验失败:");
  for (const error of errors) {
    console.error(`- ${error}`);
  }
  process.exit(1);
}

console.log("微信小程序项目配置校验通过");
