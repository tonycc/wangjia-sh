import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { PLAYWRIGHT_VERSION, THREE_VERSION } from "../src/pinned.mjs";

const root = join(dirname(fileURLToPath(import.meta.url)), "..");

test("package.json pins three and playwright versions", () => {
  const pkg = JSON.parse(readFileSync(join(root, "package.json"), "utf8"));
  assert.equal(pkg.dependencies.three, THREE_VERSION);
  assert.equal(pkg.dependencies.playwright, PLAYWRIGHT_VERSION);
});
