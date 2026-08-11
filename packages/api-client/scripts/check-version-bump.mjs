// 版本递增门：当 OpenAPI 契约或生成类型发生变化时，要求 package.json 的 version
// 相对基线分支同步递增，防止契约漂移但未发版导致消费方无法获得可追溯版本。
import { execFileSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const packageRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const packageJsonPath = path.join(packageRoot, "package.json");
const baseRef = process.env.CONTRACT_BASE_REF || "origin/main";

function git(args) {
  return execFileSync("git", args, { encoding: "utf8" }).trim();
}

function readJson(text) {
  return JSON.parse(text);
}

try {
  git(["rev-parse", "--verify", baseRef]);
} catch {
  console.warn(`跳过版本递增检查：无法解析基线引用 ${baseRef}`);
  process.exit(0);
}

const changedFiles = git(["diff", "--name-only", `${baseRef}...HEAD`])
  .split("\n")
  .filter(Boolean);

const contractChanged = changedFiles.some(
  (file) =>
    file === "packages/api-client/openapi.json" ||
    file.startsWith("packages/api-client/src/generated/"),
);

if (!contractChanged) {
  console.log("契约文件未变更，无需递增版本");
  process.exit(0);
}

let baseVersion;
try {
  baseVersion = readJson(git(["show", `${baseRef}:packages/api-client/package.json`])).version;
} catch {
  console.warn(`跳过版本递增检查：基线 ${baseRef} 中不存在 packages/api-client/package.json`);
  process.exit(0);
}

const currentVersion = readJson(fs.readFileSync(packageJsonPath, "utf8")).version;

if (baseVersion === currentVersion) {
  console.error(
    `契约已变更但版本未递增：基线 ${baseRef} 与当前均为 ${currentVersion}。\n` +
      "请按 packages/api-client/README.md 的版本升级规则递增 version 并补充变更记录。",
  );
  process.exit(1);
}

console.log(`版本递增检查通过：${baseVersion} -> ${currentVersion}`);
