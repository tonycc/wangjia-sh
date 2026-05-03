import { createApp, h } from "vue";
import ElementPlus from "element-plus";
import "element-plus/dist/index.css";

const AppShell = {
  render() {
    return h("main", { class: "admin-shell" }, [
      h("h1", "AI 装修渲染平台管理端"),
      h("p", "MVP 管理端工程骨架已初始化。"),
    ]);
  },
};

createApp(AppShell).use(ElementPlus).mount("#app");
