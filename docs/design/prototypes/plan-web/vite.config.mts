/**
 * C 端户型编辑网站原型。在仓库根目录运行：
 *   npx vite --config docs/design/prototypes/plan-web/vite.config.mts
 *   npx vite build --config docs/design/prototypes/plan-web/vite.config.mts
 * 打包结果是上级目录中的单个 HTML 文件，可直接双击打开。
 */
import { rmSync, writeFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import vue from "@vitejs/plugin-vue";
import { defineConfig, type Plugin } from "vite";

const here = dirname(fileURLToPath(import.meta.url));
const repo = resolve(here, "../../../..");
const outFile = resolve(here, "../2026-12-27-consumer-plan-web-ai-render.html");

function singleFile(): Plugin {
  return {
    name: "single-file",
    enforce: "post",
    // 等 Vite 处理完脚本再内联，否则会留下未替换的预加载标记。
    writeBundle(_, bundle) {
      const files = Object.values(bundle);
      const html = files.find((file) => file.fileName === "index.html");
      const scripts = files.filter((file) => file.type === "chunk");
      const css = files.flatMap((file) => (file.type === "asset" && file.fileName.endsWith(".css") ? [String(file.source)] : [])).join("\n");
      if (html?.type !== "asset" || scripts.length !== 1 || scripts[0].type !== "chunk") throw new Error("原型应只有一个页面和一个脚本");
      const code = scripts[0].code.replaceAll("</script", "<\\/script");
      const page = String(html.source)
        .replace(/<script[^>]*src=[^>]*><\/script>/, "")
        .replace(/<link[^>]*rel="stylesheet"[^>]*>/, () => `<style>${css}</style>`)
        .replace("</body>", () => `<script type="module">${code}</script>\n</body>`);
      writeFileSync(outFile, page);
    },
    closeBundle() {
      rmSync(resolve(here, "dist"), { recursive: true, force: true });
    },
  };
}

export default defineConfig({
  root: here,
  plugins: [vue(), singleFile()],
  resolve: {
    alias: [
      { find: "@tonycc/plan-editor/furniture3d", replacement: resolve(repo, "packages/plan-editor/src/furniture3d/index.ts") },
      { find: "@tonycc/plan-editor", replacement: resolve(repo, "packages/plan-editor/src/index.ts") },
      { find: "@plan-editor-vue", replacement: resolve(repo, "packages/plan-editor-vue/src") },
    ],
  },
  server: { port: Number(process.env.PORT) || 5190, fs: { allow: [repo] } },
  build: { assetsInlineLimit: Number.MAX_SAFE_INTEGER, cssCodeSplit: false, modulePreload: false, rollupOptions: { output: { inlineDynamicImports: true } } },
});
