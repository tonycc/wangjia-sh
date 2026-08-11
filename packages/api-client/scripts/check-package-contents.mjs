// 检查发布包内容：只允许契约相关文件进入 tarball，防止密钥、后端源码或无关产物泄漏。
import { execFileSync } from "node:child_process";
import path from "node:path";
import { fileURLToPath } from "node:url";

const packageRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");

const output = execFileSync("npm", ["pack", "--dry-run", "--json"], {
  cwd: packageRoot,
  encoding: "utf8",
});

const [packInfo] = JSON.parse(output);
const files = packInfo.files.map((file) => file.path);

const allowedPatterns = [
  /^package\.json$/,
  /^README\.md$/,
  /^openapi\.json$/,
  /^src\/generated\/[^/]+$/,
];

const unexpected = files.filter((file) => !allowedPatterns.some((pattern) => pattern.test(file)));

if (unexpected.length > 0) {
  console.error("契约包包含不允许发布的文件：");
  for (const file of unexpected) {
    console.error(`  - ${file}`);
  }
  process.exit(1);
}

console.log(`契约包内容检查通过，共 ${files.length} 个文件：`);
for (const file of files) {
  console.log(`  - ${file}`);
}
