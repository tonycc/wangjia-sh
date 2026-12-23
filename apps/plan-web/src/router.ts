import { createRouter, createWebHistory } from "vue-router";

export const router = createRouter({
  history: createWebHistory(),
  routes: [
    // 首页由 App 按登录状态显示，不占路由；未登录时打开任何地址都是首页。
    { path: "/", component: { render: () => null }, meta: { bare: true } },
    { path: "/plans", component: () => import("./pages/PlansPage.vue") },
    { path: "/find", component: () => import("./pages/FindPage.vue") },
    // 新方案首次保存后地址改为 /plans/:id，两处是同一个组件，编辑状态不丢。
    { path: "/new/:floorPlanId", component: () => import("./pages/EditorPage.vue"), props: true, meta: { bare: true } },
    { path: "/plans/:id", component: () => import("./pages/EditorPage.vue"), props: true, meta: { bare: true } },
    { path: "/:rest(.*)*", redirect: "/" },
  ],
});
