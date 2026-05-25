import vue from "@vitejs/plugin-vue";
import { defineConfig, loadEnv } from "vite";

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, ".", "");
  const apiProxyTarget = env.VITE_API_PROXY_TARGET || env.VITE_API_BASE_URL || "http://127.0.0.1:8001";

  return {
    build: {
      chunkSizeWarningLimit: 1200,
    },
    plugins: [vue()],
    server: {
      host: "0.0.0.0",
      port: 5173,
      proxy: {
        "/api": {
          changeOrigin: true,
          target: apiProxyTarget,
        },
        "/local-storage": {
          changeOrigin: true,
          target: apiProxyTarget,
        },
      },
    },
  };
});
