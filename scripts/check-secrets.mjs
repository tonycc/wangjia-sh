/**
 * 扫描版本控制候选文件（已跟踪 + 未忽略的新文件）中的已知密钥签名。
 * 只报告位置与类型，不输出命中的内容，避免密钥进入 CI 日志。
 *
 * 边界：不扫描提交历史、超过 2 MiB 的文件和含 NUL 字节的文件（含 UTF-16 文本）；
 * 只识别下列签名。密钥一旦推送，即使随后删除也必须吊销。
 */

import { execFileSync } from "node:child_process";
import { lstatSync, readFileSync, realpathSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const MAX_FILE_BYTES = 2 * 1024 * 1024;

const SIGNATURES = [
  ["私钥", /-----BEGIN (?:[A-Z]+ )*PRIVATE KEY(?: BLOCK)?-----/],
  ["腾讯云 SecretId", /\bAKID[A-Za-z0-9]{32}\b/],
  ["阿里云 AccessKey", /\bLTAI[A-Za-z0-9]{12,26}\b/],
  ["AWS AccessKey", /\bAKIA[0-9A-Z]{16}\b/],
  ["Google API Key", /\bAIza[0-9A-Za-z_-]{35}(?![0-9A-Za-z_-])/],
  ["GitHub Token", /\b(?:gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{50,})\b/],
  ["Slack Token", /\bxox[baprs]-[A-Za-z0-9-]{20,}\b/],
  // 真实密钥必含数字；据此排除 sk-sensitive-upstream-body 一类的测试占位值。
  ["模型 API Key", /\bsk-(?=[A-Za-z0-9_-]*\d)[A-Za-z0-9_-]{20,}/],
  // SecretKey 没有固定前缀，只能按变量名识别；随机值不含 - 和 _，据此排除 local-dev-… 一类占位值。
  [
    "SecretKey 赋值",
    /(?:secret[_-]?(?:access[_-]?)?key|access[_-]?key[_-]?secret)["']?\s*[:=]\s*["']?(?=[a-z0-9/+=]*\d)(?=[a-z0-9/+=]*[a-z])[a-z0-9/+=]{30,}(?![a-z0-9/+=_-])/i,
  ],
];

export function findSecrets(text) {
  return text.split(/\r?\n/).flatMap((line, index) =>
    SIGNATURES.filter(([, pattern]) => pattern.test(line)).map(([label]) => ({
      line: index + 1,
      label,
    })),
  );
}

function main() {
  const root = resolve(dirname(fileURLToPath(import.meta.url)), "..");
  const files = execFileSync(
    "git",
    ["ls-files", "-z", "--cached", "--others", "--exclude-standard"],
    { cwd: root, encoding: "utf8", maxBuffer: 64 * 1024 * 1024 },
  )
    .split("\0")
    .filter(Boolean);

  const failures = [];
  let checked = 0;
  for (const file of new Set(files)) {
    const path = resolve(root, file);
    const stat = lstatSync(path, { throwIfNoEntry: false });
    if (!stat?.isFile() || stat.size > MAX_FILE_BYTES) continue;
    const content = readFileSync(path);
    if (content.includes(0)) continue;
    checked += 1;
    for (const { line, label } of findSecrets(content.toString("utf8"))) {
      failures.push(`${file}:${line} 疑似包含${label}`);
    }
  }

  if (failures.length > 0) {
    process.stderr.write(`密钥扫描失败：\n${failures.map((item) => `- ${item}`).join("\n")}\n`);
    process.exit(1);
  }
  process.stdout.write(`密钥扫描通过（已检查 ${checked} 个文件）。\n`);
}

if (process.argv[1] && realpathSync(process.argv[1]) === realpathSync(fileURLToPath(import.meta.url))) {
  main();
}
