import { defineAsyncComponent, h, type FunctionalComponent } from "vue";

const status = (text: string, role: string): FunctionalComponent => () =>
  h("div", { role, style: "display: grid; place-items: center; height: 100%; color: var(--color-text-secondary)" }, text);

/** 切换到 3D 时才下载 three 和 3D 组件。 */
export const PlanScene3D = defineAsyncComponent({
  loader: () => import("./PlanScene3D.vue"),
  loadingComponent: status("正在加载 3D 视图…", "status"),
  // 发版后旧页面请求的文件已不存在，重试无效，只能刷新；先保存以免丢失修改。
  errorComponent: status("3D 视图加载失败，请先保存布局，再刷新页面。", "alert"),
});
