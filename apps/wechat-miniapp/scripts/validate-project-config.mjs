import { existsSync, readFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const projectRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const projectConfigPath = path.join(projectRoot, "project.config.json");
const projectConfig = JSON.parse(readFileSync(projectConfigPath, "utf8"));
const miniprogramRoot = path.join(projectRoot, projectConfig.miniprogramRoot ?? "miniprogram");
const appJsonPath = path.join(miniprogramRoot, "app.json");
const appJson = JSON.parse(readFileSync(appJsonPath, "utf8"));
const envConfigPath = path.join(miniprogramRoot, "config/env.ts");
const apiServicePath = path.join(miniprogramRoot, "services/api.ts");
const subscribeMessageServicePath = path.join(
  miniprogramRoot,
  "services/subscribe-message.ts",
);

const compilerPlugins = Array.isArray(projectConfig.setting?.useCompilerPlugins)
  ? projectConfig.setting.useCompilerPlugins
  : [];
const hasTypescriptCompiler = compilerPlugins.includes("typescript");
const errors = [];
const protectedPages = [
  "pages/plan-search/index",
  "pages/style-select/index",
  "pages/render-wait/index",
  "pages/render-result/index",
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
const bottomTabPages = [
  "pages/plan-search/index",
  "pages/style-select/index",
  "pages/render-wait/index",
  "pages/render-result/index",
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

function readText(filePath) {
  return readFileSync(filePath, "utf8");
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

if (!existsSync(envConfigPath)) {
  errors.push("config/env.ts: 缺少小程序环境配置文件");
} else {
  const envConfig = readText(envConfigPath);
  for (const field of [
    "apiBaseUrl",
    "wechatAuthMode",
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

if (!existsSync(subscribeMessageServicePath)) {
  errors.push("services/subscribe-message.ts: 缺少订阅消息授权封装");
}

if (existsSync(apiServicePath)) {
  const apiService = readText(apiServicePath);
  if (apiService.includes("http://127.0.0.1:8000")) {
    errors.push("services/api.ts: 不应硬编码 API base URL，请使用 config/env.ts");
  }
}

for (const page of protectedPages) {
  const pageScriptPath = path.join(miniprogramRoot, `${page}.ts`);
  if (!existsSync(pageScriptPath)) {
    continue;
  }

  const pageScript = readText(pageScriptPath);
  if (!pageScript.includes("requirePhoneBound") && !pageScript.includes("guardProtectedPage")) {
    errors.push(`${page}.ts: 缺少登录与手机号绑定守卫`);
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
