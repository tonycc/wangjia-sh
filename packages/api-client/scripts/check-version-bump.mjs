// 版本递增与破坏性变更门禁：
// 1. 契约文件（openapi.json / src/generated/）变更时，version 必须按 SemVer 单调递增；
// 2. 与基线 OpenAPI 对比，检测到破坏性差异时要求 major 递增；
// 3. 非破坏性契约变更要求 minor 或 major 递增（patch 仅用于非契约元数据修正）。
//
// 破坏性判定（保守策略，与 AGENTS.md 契约变更约束一致）：
// - 删除路径或操作；
// - 删除 schema、删除字段、字段类型/$ref/items 变更；
// - 新增必填字段；
// - 既有枚举值集合发生任何增删（含响应枚举扩展；小程序端以穷举 Record 映射状态，
//   新增枚举值同样会破坏旧客户端）。
import { execFileSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const packageRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const packageJsonPath = path.join(packageRoot, "package.json");
const openapiPath = path.join(packageRoot, "openapi.json");
const baseRef = process.env.CONTRACT_BASE_REF || "origin/main";

function git(args) {
  return execFileSync("git", args, { encoding: "utf8" }).trim();
}

function parseSemver(version) {
  const match = /^(\d+)\.(\d+)\.(\d+)$/.exec(version);
  if (!match) {
    throw new Error(`版本号 ${version} 不是合法的 SemVer（x.y.z）`);
  }
  return { major: Number(match[1]), minor: Number(match[2]), patch: Number(match[3]) };
}

function compareSemver(a, b) {
  for (const key of ["major", "minor", "patch"]) {
    if (a[key] !== b[key]) {
      return a[key] > b[key] ? 1 : -1;
    }
  }
  return 0;
}

function typeSignature(schema) {
  // 只比较影响契约的结构性字段，忽略描述性元数据。
  const signature = {};
  for (const key of ["type", "format", "$ref", "nullable"]) {
    if (schema[key] !== undefined) {
      signature[key] = schema[key];
    }
  }
  if (schema.items) {
    signature.items = typeSignature(schema.items);
  }
  return signature;
}

function sameEnumValues(baseEnum, currentEnum) {
  if (baseEnum === undefined && currentEnum === undefined) {
    return true;
  }
  if (!Array.isArray(baseEnum) || !Array.isArray(currentEnum)) {
    return false;
  }
  return (
    baseEnum.length === currentEnum.length &&
    baseEnum.every((value) => currentEnum.includes(value))
  );
}

function detectBreakingChanges(baseDoc, currentDoc) {
  const reasons = [];

  const basePaths = baseDoc.paths ?? {};
  const currentPaths = currentDoc.paths ?? {};
  for (const [apiPath, operations] of Object.entries(basePaths)) {
    const currentOperations = currentPaths[apiPath];
    if (!currentOperations) {
      reasons.push(`删除路径 ${apiPath}`);
      continue;
    }
    for (const method of Object.keys(operations)) {
      if (!currentOperations[method]) {
        reasons.push(`删除操作 ${method.toUpperCase()} ${apiPath}`);
      }
    }
  }

  const baseSchemas = baseDoc.components?.schemas ?? {};
  const currentSchemas = currentDoc.components?.schemas ?? {};
  for (const [name, baseSchema] of Object.entries(baseSchemas)) {
    const currentSchema = currentSchemas[name];
    if (!currentSchema) {
      reasons.push(`删除 schema ${name}`);
      continue;
    }
    if (!sameEnumValues(baseSchema.enum, currentSchema.enum)) {
      reasons.push(`枚举值变更 ${name}（含响应枚举扩展，按仓库契约规则视为破坏性）`);
    }

    const baseProps = baseSchema.properties ?? {};
    const currentProps = currentSchema.properties ?? {};
    for (const [prop, baseProp] of Object.entries(baseProps)) {
      const currentProp = currentProps[prop];
      if (!currentProp) {
        reasons.push(`删除字段 ${name}.${prop}`);
        continue;
      }
      if (JSON.stringify(typeSignature(baseProp)) !== JSON.stringify(typeSignature(currentProp))) {
        reasons.push(`字段类型变更 ${name}.${prop}`);
      }
      if (!sameEnumValues(baseProp.enum, currentProp.enum)) {
        reasons.push(`枚举值变更 ${name}.${prop}（含响应枚举扩展，按仓库契约规则视为破坏性）`);
      }
    }

    const baseRequired = new Set(baseSchema.required ?? []);
    for (const required of currentSchema.required ?? []) {
      if (!baseRequired.has(required)) {
        reasons.push(`新增必填字段 ${name}.${required}`);
      }
    }
  }

  return reasons;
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
let baseOpenapi;
try {
  baseVersion = JSON.parse(git(["show", `${baseRef}:packages/api-client/package.json`])).version;
  baseOpenapi = JSON.parse(git(["show", `${baseRef}:packages/api-client/openapi.json`]));
} catch {
  console.warn(`跳过版本递增检查：基线 ${baseRef} 中不存在契约包文件`);
  process.exit(0);
}

const currentVersion = JSON.parse(fs.readFileSync(packageJsonPath, "utf8")).version;
const currentOpenapi = JSON.parse(fs.readFileSync(openapiPath, "utf8"));

const base = parseSemver(baseVersion);
const current = parseSemver(currentVersion);

if (compareSemver(current, base) <= 0) {
  console.error(
    `版本必须单调递增：基线 ${baseVersion}，当前 ${currentVersion}。\n` +
      "请按 packages/api-client/README.md 的版本升级规则递增 version 并补充变更记录。",
  );
  process.exit(1);
}

const breakingReasons = detectBreakingChanges(baseOpenapi, currentOpenapi);

if (breakingReasons.length > 0) {
  if (current.major <= base.major) {
    console.error(
      "检测到破坏性契约变更，必须递增主版本（major）：\n" +
        breakingReasons.map((reason) => `  - ${reason}`).join("\n") +
        `\n当前版本 ${currentVersion} 未相对基线 ${baseVersion} 递增 major。\n` +
        "破坏性变更还须先完成服务端兼容（线上版与待发布版并存），详见 README。",
    );
    process.exit(1);
  }
  console.warn(
    "检测到破坏性契约变更，已按 major 递增：\n" +
      breakingReasons.map((reason) => `  - ${reason}`).join("\n"),
  );
} else if (current.minor === base.minor && current.major === base.major) {
  console.error(
    `契约已变更但仅递增 patch（${baseVersion} -> ${currentVersion}）。\n` +
      "契约变更至少需要递增次版本（minor）；patch 仅用于非契约元数据修正。",
  );
  process.exit(1);
}

console.log(`版本递增检查通过：${baseVersion} -> ${currentVersion}`);
