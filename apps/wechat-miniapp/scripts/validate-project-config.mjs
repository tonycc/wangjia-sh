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
  "pages/task-list/index",
  "pages/task-detail/index",
];
const requiredPages = [
  "pages/task-list/index",
  "pages/task-detail/index",
];
const requiredTabPages = [
  "pages/plan-search/index",
  "pages/task-list/index",
  "pages/profile/index",
];
const allowedTabIconExtensions = new Set([".png", ".jpg", ".jpeg"]);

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
  for (const field of ["apiBaseUrl", "wechatAuthMode", "pollingIntervalMs", "renderWaitBudgetMs"]) {
    if (!envConfig.includes(field)) {
      errors.push(`config/env.ts: 缺少环境配置字段 ${field}`);
    }
  }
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

if (!appJson.tabBar || !Array.isArray(appJson.tabBar.list)) {
  errors.push("app.json 缺少底部 tabBar 配置");
} else {
  const tabItems = appJson.tabBar.list;
  const tabPagePaths = tabItems.map((item) => item.pagePath);
  for (const page of requiredTabPages) {
    if (!tabPagePaths.includes(page)) {
      errors.push(`tabBar 缺少页面: ${page}`);
    }
  }

  for (const item of tabItems) {
    for (const field of ["text", "iconPath", "selectedIconPath"]) {
      if (!item[field]) {
        errors.push(`tabBar ${item.pagePath ?? "未知页面"} 缺少字段: ${field}`);
      }
    }

    for (const field of ["iconPath", "selectedIconPath"]) {
      if (!item[field]) {
        continue;
      }

      const iconPath = path.join(miniprogramRoot, item[field]);
      if (!existsSync(iconPath)) {
        errors.push(`tabBar 图标不存在: ${item[field]}`);
      }

      const extension = path.extname(item[field]).toLowerCase();
      if (!allowedTabIconExtensions.has(extension)) {
        errors.push(`tabBar 图标格式不支持: ${item[field]}，仅支持 .png、.jpg、.jpeg`);
      }
    }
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
