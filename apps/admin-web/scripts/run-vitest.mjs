import { spawnSync } from "node:child_process";
import { resolve } from "node:path";

const vitestBin = resolve(import.meta.dirname, "../../../node_modules/vitest/vitest.mjs");
const nodeFlags = process.allowedNodeEnvironmentFlags.has("--no-experimental-webstorage")
  ? ["--no-experimental-webstorage"]
  : [];

const result = spawnSync(
  process.execPath,
  [...nodeFlags, vitestBin, "run", ...process.argv.slice(2)],
  { stdio: "inherit" },
);

process.exit(result.status ?? 1);
