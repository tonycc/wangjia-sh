// M3：改墙合同已退役；直接核对当前后端 OpenAPI 与生成类型，防止检查退化为空操作。
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { mkdtempSync, readFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const root = resolve(dirname(fileURLToPath(import.meta.url)), "../../..");
const schema = join(root, "packages/api-client/openapi.json");
const actual = execFileSync("uv", ["run", "python", "-c",
  "import json; from app.main import app; print(json.dumps(app.openapi(), ensure_ascii=False))"],
  { cwd: join(root, "apps/api"), encoding: "utf8", maxBuffer: 16 * 1024 * 1024 });
assert.deepEqual(JSON.parse(readFileSync(schema, "utf8")), JSON.parse(actual),
  "后端 OpenAPI 已变化，请重新导出契约");
const temporary = mkdtempSync(join(tmpdir(), "openapi-drift-"));
try {
  const generated = join(temporary, "schema.d.ts");
  execFileSync("npm",
    ["exec", "--offline", "--workspace", "packages/api-client", "--",
      "openapi-typescript", schema, "-o", generated], { cwd: root, stdio: "pipe" });
  assert.equal(readFileSync(generated, "utf8"),
    readFileSync(join(root, "packages/api-client/src/generated/schema.d.ts"), "utf8"),
    "生成类型与 OpenAPI 不一致，请重新生成");
} finally {
  rmSync(temporary, { recursive: true, force: true });
}
console.log("OpenAPI 与生成类型漂移检查通过");
