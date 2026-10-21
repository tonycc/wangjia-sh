// tsc (module: ES2020 + bundler) 写出的相对导入无扩展名；Node / Vitest 原生 ESM 需要 .js。
import { readdirSync, readFileSync, statSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const esmRoot = join(dirname(fileURLToPath(import.meta.url)), "../dist/esm");

function walk(dir) {
  for (const name of readdirSync(dir)) {
    const file = join(dir, name);
    if (statSync(file).isDirectory()) {
      walk(file);
      continue;
    }
    if (!name.endsWith(".js")) continue;
    const source = readFileSync(file, "utf8");
    const next = source.replace(
      /(from\s+|import\s*\(\s*)(["'])(\.[^"']+)\2/g,
      (match, prefix, quote, spec) => {
        if (/\.(js|json|mjs|cjs|node|wasm)$/.test(spec)) return match;
        return `${prefix}${quote}${spec}.js${quote}`;
      },
    );
    if (next !== source) writeFileSync(file, next);
  }
}

walk(esmRoot);
