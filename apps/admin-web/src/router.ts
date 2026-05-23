import { createRouter, createWebHistory } from "vue-router";

const router = createRouter({
  history: createWebHistory(),
  routes: [
    {
      component: () => import("./views/dashboard/index.vue"),
      path: "/",
    },
    {
      component: () => import("./views/render-jobs/index.vue"),
      path: "/render-jobs",
    },
    {
      component: () => import("./views/render-jobs/detail.vue"),
      path: "/render-jobs/:jobId",
      props: true,
    },
    {
      component: () => import("./views/style-templates/index.vue"),
      path: "/style-templates",
    },
    {
      component: () => import("./views/leads/index.vue"),
      path: "/leads",
    },
    {
      component: () => import("./views/leads/detail.vue"),
      path: "/leads/:leadId",
      props: true,
    },
    {
      component: () => import("./views/users/index.vue"),
      path: "/users",
    },
    {
      component: () => import("./views/users/detail.vue"),
      path: "/users/:userId",
      props: true,
    },
  ],
});

export default router;
