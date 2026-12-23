import vue from "@vitejs/plugin-vue";
import { loadEnv } from "vite";
import { defineConfig } from "vitest/config";

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, ".", "");
  return {
    plugins: [vue()],
    // three 只在 3D 场景中按需加载。
    build: { chunkSizeWarningLimit: 800 },
    server: {
      port: Number(env.PORT) || 5180,
      proxy: { "/api": { target: env.VITE_API_PROXY_TARGET || "http://127.0.0.1:8001" } },
    },
    test: {
      environment: "jsdom",
      setupFiles: ["./src/test-setup.ts"],
      // 编辑页按组件引用 Element Plus 的样式，需由 Vite 处理。
      server: { deps: { inline: ["element-plus"] } },
    },
  };
});
