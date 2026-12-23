/**
 * 统一校验入口：本地与 CI 共用同一份命令清单。
 *
 *   npm run verify                  全部分组
 *   npm run verify -- repo admin    只运行指定分组
 *   npm run verify -- --list        以 JSON 列出各分组的命令，不执行
 */

import { spawnSync } from "node:child_process";
import { readFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const root = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const api = resolve(root, "apps/api");

const CONTRACT_FILES = [
  "packages/api-client/openapi.json",
  "packages/api-client/src/generated/schema.d.ts",
];

const step = (command, cwd = root) => ({ command, cwd });

// 与生成前的内容比较而不是 git diff：本地允许契约已重新生成但尚未提交。
function contractsUpToDate() {
  const read = () => CONTRACT_FILES.map((file) => readFileSync(resolve(root, file), "utf8"));
  const before = read();
  if (!run(step("uv run --frozen python scripts/export_openapi.py", api))) return false;
  if (!run(step("npm --workspace packages/api-client run generate"))) return false;
  const after = read();
  const changed = CONTRACT_FILES.filter((_, index) => before[index] !== after[index]);
  if (changed.length === 0) return true;
  process.stderr.write(`契约产物已过期，现已重新生成，请检查并提交：\n- ${changed.join("\n- ")}\n`);
  return false;
}

const GROUPS = {
  repo: [
    step("npm run check:ai-render-retired-paths"),
    step("npm run check:repo-policy"),
    step("npm run check:secrets"),
    step("node --test scripts/check-secrets.test.mjs"),
    step("python3 scripts/check_attempt_fencing.py"),
  ],
  contracts: [
    { command: "导出 OpenAPI 并核对生成类型", run: contractsUpToDate },
    step("npm run check:openapi-drift"),
    step("npm --workspace packages/api-client run typecheck"),
    step("npm --workspace packages/api-client run test"),
    step("npm --workspace packages/api-client run check:contents"),
    step("npm --workspace packages/shared-contracts run typecheck"),
  ],
  admin: [
    step("npm --workspace packages/plan-editor run typecheck"),
    step("npm --workspace packages/plan-editor run test"),
    // 编辑器组件和管理端引用 plan-editor 的构建产物，先重建，避免用旧产物得出错误结论。
    step("npm --workspace packages/plan-editor run build"),
    step("npm --workspace packages/plan-editor-vue run typecheck"),
    step("npm --workspace packages/plan-editor-vue run test"),
    step("npm run typecheck:admin"),
    step("npm run lint:admin"),
    step("npm --workspace apps/admin-web run validate:ui"),
    step("npm --workspace apps/admin-web run test"),
    step("npm --workspace apps/admin-web run build"),
    step("npm --workspace apps/plan-web run typecheck"),
    step("npm --workspace apps/plan-web run test"),
    step("npm --workspace apps/plan-web run build"),
  ],
  // CI 的 verify-api 直接分片运行 pytest，不经过本分组。
  api: [
    step("uv run --frozen ruff check app tests", api),
    step("uv run --frozen pytest -n 4 --dist=worksteal tests", api),
  ],
};

function run({ command, cwd }) {
  return spawnSync(command, { cwd, stdio: "inherit", shell: true }).status === 0;
}

const requested = process.argv.slice(2);
if (requested.length === 1 && requested[0] === "--list") {
  const commands = Object.entries(GROUPS).map(([name, items]) => [
    name,
    items.map(({ command }) => command),
  ]);
  process.stdout.write(`${JSON.stringify(Object.fromEntries(commands))}\n`);
  process.exit(0);
}
const unknown = requested.filter((name) => !Object.hasOwn(GROUPS, name));
if (unknown.length > 0) {
  process.stderr.write(`未知分组：${unknown.join("、")}。可选：${Object.keys(GROUPS).join("、")}\n`);
  process.exit(2);
}

const failures = [];
for (const name of requested.length > 0 ? new Set(requested) : Object.keys(GROUPS)) {
  for (const item of GROUPS[name]) {
    process.stdout.write(`\n[${name}] ${item.command}\n`);
    if (!(item.run ? item.run() : run(item))) failures.push(`[${name}] ${item.command}`);
  }
}

if (failures.length > 0) {
  process.stderr.write(`\n校验失败：\n- ${failures.join("\n- ")}\n`);
  process.exit(1);
}
process.stdout.write("\n校验通过。\n");
