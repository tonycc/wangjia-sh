import assert from "node:assert/strict";
import { test } from "node:test";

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
  ].join("\n");
  assert.deepEqual(findSecrets(text), []);
});
