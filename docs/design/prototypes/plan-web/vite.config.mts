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
const outFile = resolve(here, "../2026-12-22-consumer-plan-web.html");

/** 直接使用管理端的 3D 组件，只调整选中颜色、镜头距离和触屏拖动，并在手机和首页上关闭环境光遮蔽。找不到原文时报错，避免悄悄失效。 */
function tuneScene(): Plugin {
  const phone = "window.innerWidth < 768";
  const edits: [string, string, number][] = [
    ["0x14b8a6", "0xd06e44", 3],
    ["0x0f766e", "0xb5532b", 1],
    ["Math.min(window.devicePixelRatio || 1, 2)", `Math.min(window.devicePixelRatio || 1, ${phone} || el.closest("[data-showcase]") ? 1.5 : 2)`, 1],
    // 竖屏上拉远镜头，让整套户型都在画面里。
    ["radius * 2.55", "radius * 2.7 * Math.max(1, 1.08 / camera.aspect)", 1],
    ["radius * 2.75", "radius * 2.75 * Math.max(1, 1.08 / camera.aspect)", 1],
    // 触屏上先点选才能拖动，否则手指落在家具上就无法转动视角。
    [
      'if (target?.kind !== "furniture" || !renderer || !controls) return;',
      'if (target?.kind !== "furniture" || !renderer || !controls || (event.pointerType === "touch" && target.id !== props.selectedId)) return;',
      1,
    ],
    // 首页的画布透明，房子叠在页面的色块和大字上。
    ["alpha: false", 'alpha: Boolean(el.closest("[data-showcase]"))', 1],
    // 摆好镜头后通知页面，首页据此接管镜头；编辑器不监听，不受影响。
    [
      "controls.target.set(center.x, 0.25, center.z);\n  controls.update();",
      'controls.target.set(center.x, 0.25, center.z);\n  controls.update();\n  containerEl.value?.dispatchEvent(new CustomEvent("framed", { bubbles: true, detail: { camera, controls, scene, renderer } }));',
      1,
    ],
    // 首页自己决定什么时候重画，画面不变时不占用显卡。
    ["  animate();\n}", '  if (!el.closest("[data-showcase]")) animate();\n}', 1],
    ["composer = new EffectComposer(renderer);", `if (${phone} || el.closest("[data-showcase]")) throw new Error("skip"); composer = new EffectComposer(renderer);`, 1],
  ];
  return {
    name: "tune-scene",
    enforce: "pre",
    transform(code, id) {
      if (!id.endsWith("/PlanScene3D.vue")) return null;
      return edits.reduce((text, [from, to, count]) => {
        const parts = text.split(from);
        if (parts.length !== count + 1) throw new Error(`PlanScene3D.vue 已变化，请更新原型的替换规则：${from}`);
        return parts.join(to);
      }, code);
    },
  };
}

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
  plugins: [tuneScene(), vue(), singleFile()],
  resolve: {
    alias: [
      { find: "@tonycc/plan-editor/furniture3d", replacement: resolve(repo, "packages/plan-editor/src/furniture3d/index.ts") },
      { find: "@tonycc/plan-editor", replacement: resolve(repo, "packages/plan-editor/src/index.ts") },
      { find: "@ops-layout", replacement: resolve(repo, "apps/admin-web/src/ops-layout") },
    ],
  },
  server: { port: Number(process.env.PORT) || 5190, fs: { allow: [repo] } },
  build: { assetsInlineLimit: Number.MAX_SAFE_INTEGER, cssCodeSplit: false, modulePreload: false, rollupOptions: { output: { inlineDynamicImports: true } } },
});
