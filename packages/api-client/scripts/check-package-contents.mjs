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
const files = packInfo.files.map((file) => file.path).sort();

// 精确白名单：发布包只允许以下 4 个文件，任何新增文件（包括 src/generated/ 下的
// 其他文件）都必须显式修改本清单，防止调试快照或敏感临时文件混入 tarball。
const requiredFiles = [
  "README.md",
  "openapi.json",
  "package.json",
  "src/generated/schema.d.ts",
].sort();

const unexpected = files.filter((file) => !requiredFiles.includes(file));
const missing = requiredFiles.filter((file) => !files.includes(file));

if (unexpected.length > 0 || missing.length > 0) {
  if (unexpected.length > 0) {
    console.error("契约包包含不允许发布的文件：");
    for (const file of unexpected) {
      console.error(`  - ${file}`);
    }
  }
  if (missing.length > 0) {
    console.error("契约包缺少必需文件：");
    for (const file of missing) {
      console.error(`  - ${file}`);
    }
  }
  process.exit(1);
}

console.log(`契约包内容检查通过，共 ${files.length} 个文件：`);
for (const file of files) {
  console.log(`  - ${file}`);
}
