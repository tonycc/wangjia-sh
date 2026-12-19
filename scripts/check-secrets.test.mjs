import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { mkdtempSync, rmSync, symlinkSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";

import { findSecrets } from "./check-secrets.mjs";

// 样例在运行时拼接，避免测试文件自身命中扫描。
const samples = {
  私钥: ["-----BEGIN ", "RSA PRIVATE KEY-----"],
  "腾讯云 SecretId": ["AKID", "a1B2c3D4".repeat(4)],
  "阿里云 AccessKey": ["LTAI", "5tA1b2C3d4E5f6G7h8J9"],
  "AWS AccessKey": ["AKIA", "ABCDEFGH12345678"],
  "Google API Key": ["AIza", "a1B2c3D".repeat(5)],
  "GitHub Token": ["ghp_", "a1B2c3".repeat(6)],
  "Slack Token": ["xoxb-", "1234567890-abcdefghij"],
  "模型 API Key": ["sk-", "a1b2c3d4".repeat(4)],
};

const variants = [
  ["PGP 私钥", "私钥", ["-----BEGIN ", "PGP PRIVATE KEY BLOCK-----"]],
  ["以 - 结尾的 Google API Key", "Google API Key", ["AIza", "a1B2c3D".repeat(4), "a1B2c3-"]],
];

const secretKeyValue = "a1B2c3D4".repeat(4);
const secretKeyLines = [
  `COS_SECRET_KEY=${secretKeyValue}`,
  `"secretKey": "${secretKeyValue}"`,
  `secret_access_key = '${"a1B2c3D/".repeat(5)}'`,
  `ACCESS_KEY_SECRET: ${secretKeyValue}`,
  `JWT_SECRET_KEY=${"0a1b2c3d".repeat(8)}`,
];

for (const [name, label, parts] of variants) {
  test(`识别${name}`, () => {
    assert.deepEqual(findSecrets(`key = "${parts.join("")}"`), [{ line: 1, label }]);
  });
}

test("识别各种写法的 SecretKey 赋值", () => {
  assert.deepEqual(
    findSecrets(secretKeyLines.join("\n")),
    secretKeyLines.map((_, index) => ({ line: index + 1, label: "SecretKey 赋值" })),
  );
});

test("经符号链接路径运行时仍会扫描", () => {
  const directory = mkdtempSync(join(tmpdir(), "check-secrets-"));
  try {
    const link = join(directory, "scripts");
    symlinkSync(dirname(fileURLToPath(import.meta.url)), link, "dir");
    const result = spawnSync(process.execPath, [join(link, "check-secrets.mjs")], {
      encoding: "utf8",
    });
    assert.match(result.stdout + result.stderr, /密钥扫描/);
  } finally {
    rmSync(directory, { recursive: true, force: true });
  }
});

for (const [label, parts] of Object.entries(samples)) {
  test(`识别${label}并给出行号`, () => {
    assert.deepEqual(findSecrets(`第一行\nkey = "${parts.join("")}"`), [{ line: 2, label }]);
  });
}

test("不误报占位值与普通文本", () => {
  const text = [
    "sk-sensitive-upstream-body",
    "AI_INTERIOR_OBJECT_STORAGE_SECRET_ACCESS_KEY=请写入本机对象存储访问密钥",
    "task-1234567890abcdefghijklmn",
    "-----BEGIN PUBLIC KEY-----",
    "SECRET_KEY=local-development-secret-key-1234567890",
    "SECRET_KEY=CHANGE_ME_TO_A_RANDOM_VALUE_32_CHARS",
    "secret_key = settings.object_storage_secret_key_v2",
  ].join("\n");
  assert.deepEqual(findSecrets(text), []);
});
