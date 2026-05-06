import { existsSync, readFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const projectRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const projectConfigPath = path.join(projectRoot, "project.config.json");
const projectConfig = JSON.parse(readFileSync(projectConfigPath, "utf8"));
const miniprogramRoot = path.join(projectRoot, projectConfig.miniprogramRoot ?? "miniprogram");
const appJsonPath = path.join(miniprogramRoot, "app.json");
const appJson = JSON.parse(readFileSync(appJsonPath, "utf8"));

const compilerPlugins = Array.isArray(projectConfig.setting?.useCompilerPlugins)
  ? projectConfig.setting.useCompilerPlugins
  : [];
const hasTypescriptCompiler = compilerPlugins.includes("typescript");
const errors = [];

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

if (errors.length > 0) {
  console.error("微信小程序项目配置校验失败:");
  for (const error of errors) {
    console.error(`- ${error}`);
  }
  process.exit(1);
}

console.log("微信小程序项目配置校验通过");
