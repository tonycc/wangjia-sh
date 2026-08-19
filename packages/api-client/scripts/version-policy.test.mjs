// hasValidBreakingBump 版本策略单元测试（node:test，无外部依赖）。
import assert from "node:assert/strict";
import { test } from "node:test";
import { hasValidBreakingBump, parseSemver } from "./version-policy.mjs";

const v = parseSemver;

test("0.x 破坏性：minor 递增通过", () => {
  assert.equal(hasValidBreakingBump(v("0.1.0"), v("0.5.0")), true);
});

test("0.x 破坏性：仅 patch 递增失败", () => {
  assert.equal(hasValidBreakingBump(v("0.4.0"), v("0.4.1")), false);
});

test("稳定版破坏性：仅 minor 递增失败", () => {
  assert.equal(hasValidBreakingBump(v("1.2.0"), v("1.3.0")), false);
});

test("稳定版破坏性：major 递增通过", () => {
  assert.equal(hasValidBreakingBump(v("1.2.0"), v("2.0.0")), true);
});

test("版本回退或不递增失败", () => {
  assert.equal(hasValidBreakingBump(v("0.5.0"), v("0.5.0")), false);
  assert.equal(hasValidBreakingBump(v("0.5.0"), v("0.4.0")), false);
  assert.equal(hasValidBreakingBump(v("2.0.0"), v("1.9.0")), false);
});
