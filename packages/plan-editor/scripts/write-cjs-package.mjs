// 让 dist/cjs 在包根 type:module 下仍按 CommonJS 解析（微信 miniprogram / Node require）。
// 微信「构建 npm」只拷贝 miniprogram 目录内容，因此该 package.json 必须自带 name/main。
// 另：把 polygon-clipping UMD 打进 CJS，避免微信漏打其依赖 splaytree。
import {
  copyFileSync,
  existsSync,
  mkdirSync,
  readFileSync,
  writeFileSync,
} from "node:fs";
import { createRequire } from "node:module";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const root = join(dirname(fileURLToPath(import.meta.url)), "..");
const require = createRequire(import.meta.url);
const rootPkg = JSON.parse(readFileSync(join(root, "package.json"), "utf8"));
const cjsRoot = join(root, "dist/cjs");

const cjsPkg = {
  name: rootPkg.name,
  version: rootPkg.version,
  description: rootPkg.description,
  license: rootPkg.license,
  type: "commonjs",
  main: "index.js",
  types: "../esm/index.d.ts",
};
writeFileSync(join(cjsRoot, "package.json"), `${JSON.stringify(cjsPkg, null, 2)}\n`);

const pcPkgJson = require.resolve("polygon-clipping/package.json");
const pcUmd = join(dirname(pcPkgJson), "dist/polygon-clipping.umd.min.js");
if (!existsSync(pcUmd)) {
  throw new Error(`缺少 polygon-clipping UMD: ${pcUmd}`);
}
const vendorDir = join(cjsRoot, "vendor");
mkdirSync(vendorDir, { recursive: true });
copyFileSync(pcUmd, join(vendorDir, "polygon-clipping.js"));

const geometryPath = join(cjsRoot, "internal/geometry.js");
const geometry = readFileSync(geometryPath, "utf8");
const patched = geometry.replace(
  /require\(["']polygon-clipping["']\)/g,
  'require("../vendor/polygon-clipping")',
);
if (patched === geometry) {
  throw new Error("未找到 geometry.js 中的 require(\"polygon-clipping\")，CJS vendor 补丁失败");
}
writeFileSync(geometryPath, patched);
