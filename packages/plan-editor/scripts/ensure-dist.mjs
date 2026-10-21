import { accessSync } from "node:fs";
import { spawnSync } from "node:child_process";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const root = join(dirname(fileURLToPath(import.meta.url)), "..");
try {
  accessSync(join(root, "dist/esm/index.js"));
  accessSync(join(root, "dist/cjs/index.js"));
} catch {
  const result = spawnSync("npm", ["run", "build"], { cwd: root, stdio: "inherit", shell: true });
  process.exit(result.status ?? 1);
}
