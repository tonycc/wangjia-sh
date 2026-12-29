import { ref } from "vue";
import { createRouter, createWebHistory, type Router } from "vue-router";

export const router = createRouter({
  history: createWebHistory(),
  routes: [
    // 首页由 App 按登录状态显示，不占路由；未登录时打开任何地址都是首页。
    { path: "/", component: { render: () => null }, meta: { bare: true } },
    { path: "/plans", component: () => import("./pages/PlansPage.vue") },
    { path: "/find", component: () => import("./pages/FindPage.vue") },
    { path: "/renders", component: () => import("./pages/RendersPage.vue") },
    { path: "/me", component: () => import("./pages/MePage.vue") },
    // 新方案首次保存后地址改为 /plans/:id，两处是同一个组件，编辑状态不丢。
    { path: "/new/:floorPlanId", component: () => import("./pages/EditorPage.vue"), props: true },
    { path: "/plans/:id", component: () => import("./pages/EditorPage.vue"), props: true },
    { path: "/:rest(.*)*", redirect: "/" },
  ],
});

/** 页面脚本没有加载出来的地址；断网或刚发布过新版本时出现。 */
export const failedPath = ref("");

export function watchFailures(router: Router) {
  router.onError((_error, to) => { failedPath.value = to.fullPath; });
  router.afterEach((_to, _from, failure) => { if (!failure) failedPath.value = ""; });
}
watchFailures(router);
