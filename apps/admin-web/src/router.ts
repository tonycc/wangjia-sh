import { createRouter, createWebHistory } from "vue-router";

import { hasAdminCredential } from "./api/client";

function getSafeRedirect(value: unknown): string {
  if (typeof value !== "string" || value.startsWith("/login") || value.startsWith("//")) {
    return "/";
  }

  return value.startsWith("/") ? value : "/";
}

const router = createRouter({
  history: createWebHistory(),
  routes: [
    {
      component: () => import("./views/login/index.vue"),
      meta: { public: true },
      path: "/login",
    },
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
    {
      component: () => import("./views/config/quota.vue"),
      path: "/config/quota",
    },
    {
      component: () => import("./views/config/rendering.vue"),
      path: "/config/rendering",
    },
    {
      component: () => import("./views/config/feature-flags.vue"),
      path: "/config/feature-flags",
    },
    {
      component: () => import("./views/config/ai-providers.vue"),
      path: "/config/ai-providers",
    },
    {
      component: () => import("./views/config/kujiale.vue"),
      path: "/config/kujiale",
    },
  ],
});

router.beforeEach((to) => {
  const hasCredential = hasAdminCredential();

  if (to.path === "/login" && hasCredential) {
    return getSafeRedirect(to.query.redirect);
  }

  if (!to.meta.public && !hasCredential) {
    return {
      path: "/login",
      query: { redirect: to.fullPath },
    };
  }

  return true;
});

export default router;
