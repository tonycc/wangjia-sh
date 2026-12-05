/**
 * Repository-wide executable policy guard.
 *
 * Replaces prose rules in AGENTS.md:
 * - No tracked secrets / .env files / build outputs / OS or test caches
 * - No broken relative Markdown links across tracked docs
 * - packages/api-client/src/generated contains only expected generated artifacts
 */

import { execFileSync } from "node:child_process";
import { existsSync, readFileSync } from "node:fs";
import { dirname, normalize, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const root = resolve(dirname(fileURLToPath(import.meta.url)), "..");

const tracked = execFileSync("git", ["ls-files", "-z"], {
  cwd: root,
  encoding: "utf8",
})
  .split("\0")
  .filter(Boolean);

const failures = [];

// 1. Forbidden tracked files (.env, dist/, __pycache__, .pytest_cache, .DS_Store)
const FORBIDDEN_PATTERNS = [
  {
    id: "env_file",
    test: (file) =>
      /(?:^|\/)\.env(?:\.[^/]+)?$/.test(file) && !/\.example$/.test(file),
    message: "Do not commit .env files (commit only *.env.example)",
  },
  {
    id: "dist_output",
    test: (file) => /(?:^|\/)dist\//.test(file),
    message: "Do not commit compiled dist/ outputs",
  },
  {
    id: "python_cache",
    test: (file) => /(?:^|\/)(?:__pycache__|\.pytest_cache|\.ruff_cache)\//.test(file),
    message: "Do not commit Python/test cache artifacts",
  },
  {
    id: "os_junk",
    test: (file) => /(?:^|\/)\.DS_Store$/.test(file),
    message: "Do not commit .DS_Store files",
  },
];

for (const file of tracked) {
  for (const rule of FORBIDDEN_PATTERNS) {
    if (rule.test(file)) {
      failures.push(`[${rule.id}] ${file}: ${rule.message}`);
    }
  }
}

// 2. Generated API client directory integrity (expected files only)
const ALLOWED_GENERATED_FILES = new Set([
  "packages/api-client/src/generated/schema.d.ts",
]);
for (const file of tracked) {
  if (file.startsWith("packages/api-client/src/generated/") && !ALLOWED_GENERATED_FILES.has(file)) {
    failures.push(
      `[generated_client] Unexpected file in packages/api-client/src/generated/: ${file}`,
    );
  }
}

// 3. Relative Markdown links check across all tracked .md files
const LINK_RE = /\[[^\]]+\]\(([^)#\s]+)(?:#[^)]*)?\)/g;
const mdFiles = tracked.filter((file) => file.endsWith(".md") && existsSync(resolve(root, file)));

for (const file of mdFiles) {
  const baseDir = dirname(resolve(root, file));
  const lines = readFileSync(resolve(root, file), "utf8").split(/\r?\n/);
  let inFence = false;
  for (let i = 0; i < lines.length; i += 1) {
    const line = lines[i];
    if (/^\s*`{3,}/.test(line)) {
      inFence = !inFence;
      continue;
    }
    if (inFence) continue;

    let match;
    LINK_RE.lastIndex = 0;
    while ((match = LINK_RE.exec(line)) !== null) {
      const target = match[1];
      if (
        target.startsWith("http://") ||
        target.startsWith("https://") ||
        target.startsWith("mailto:") ||
        target.startsWith("file://") ||
        target.startsWith("#") ||
        target.startsWith("<")
      ) {
        continue;
      }
      const resolved = normalize(resolve(baseDir, target));
      if (!existsSync(resolved)) {
        failures.push(`[broken_md_link] ${file}:${i + 1} -> ${target}`);
      }
    }
  }
}

if (failures.length > 0) {
  process.stderr.write("Repository policy check failed:\n");
  for (const failure of failures) {
    process.stderr.write(`- ${failure}\n`);
  }
  process.exit(1);
}

process.stdout.write(
  `Repository policy check passed (${tracked.length} tracked files, ${mdFiles.length} markdown files checked).\n`,
);
