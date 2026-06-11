import { createRouter, createWebHistory } from "vue-router";
import { useAuthStore } from "./stores/auth";
import { useIdentityStore } from "./stores/identity";

const router = createRouter({
  history: createWebHistory(),
  routes: [
    {
      path: "/login",
      name: "login",
      component: () => import("./views/auth/Login.vue"),
      meta: { public: true },
    },
    {
      path: "/select-tenant",
      name: "tenant-select",
      component: () => import("./views/auth/TenantSelect.vue"),
      meta: { public: true },
    },
    {
      path: "/select-entry",
      name: "select-entry",
      component: () => import("./views/auth/EntrySelect.vue"),
    },
    {
      path: "/supply",
      component: () => import("./layouts/SupplyLayout.vue"),
      children: [
        {
          path: "",
          component: () => import("./views/supply/SupplyHome.vue"),
        },
        {
          path: "sessions",
          component: () => import("./views/identity/MySessions.vue"),
        },
        {
          path: "roles",
          component: () => import("./views/tenant-admin/RoleManagement.vue"),
          meta: { permission: "tenant:role:manage" },
        },
        {
          path: "members",
          component: () => import("./views/tenant-admin/MemberRoles.vue"),
          meta: { permission: "tenant:member:manage" },
        },
        // /supply/members/sessions — member SU session management (differs from /supply/sessions which is the current user's own sessions)
        {
          path: "members/sessions",
          component: () => import("./views/tenant-admin/MemberSessions.vue"),
          meta: { permission: "tenant:member:manage" },
        },
        {
          path: "quote/list",
          component: () => import("./views/quote/QuoteList.vue"),
          meta: { permission: "quote:read" },
        },
        {
          path: "quote/:id",
          component: () => import("./views/quote/QuoteDetail.vue"),
          meta: { permission: "quote:read" },
        },
        {
          path: "materials/list",
          component: () => import("./views/material/MaterialList.vue"),
          meta: { permission: "material:read" },
        },
        {
          path: "materials/detail/:id",
          component: () => import("./views/material/MaterialDetail.vue"),
          meta: { permission: "material:read" },
        },
        {
          path: "materials/categories",
          component: () => import("./views/material/CategoryTree.vue"),
          meta: { permission: "material:write" },
        },
        {
          path: "materials/brands",
          component: () => import("./views/material/BrandList.vue"),
          meta: { permission: "material:write" },
        },
        {
          path: "materials/products",
          component: () => import("./views/material/ProductList.vue"),
          meta: { permission: "material:write" },
        },
        {
          path: "materials/skus",
          component: () => import("./views/material/SkuList.vue"),
          meta: { permission: "material:write" },
        },
        {
          path: "materials/price-lists",
          component: () => import("./views/material/PriceListEditor.vue"),
          meta: { permission: "material:price:write" },
        },
        {
          path: "admin",
          component: () => import("./views/dashboard/index.vue"),
          meta: { title: "运营概览", permission: "admin:read" },
        },
        {
          path: "admin/render-jobs",
          component: () => import("./views/render-jobs/index.vue"),
          meta: { title: "渲染任务", permission: "admin:read" },
        },
        {
          path: "admin/render-jobs/:id",
          component: () => import("./views/render-jobs/detail.vue"),
          meta: { title: "任务详情", permission: "admin:read" },
        },
        {
          path: "admin/leads",
          component: () => import("./views/leads/index.vue"),
          meta: { title: "线索管理", permission: "admin:leads:write" },
        },
        {
          path: "admin/leads/:id",
          component: () => import("./views/leads/detail.vue"),
          meta: { title: "线索详情", permission: "admin:leads:write" },
        },
        {
          path: "admin/users",
          component: () => import("./views/users/index.vue"),
          meta: { title: "用户管理", permission: "admin:read" },
        },
        {
          path: "admin/users/:id",
          component: () => import("./views/users/detail.vue"),
          meta: { title: "用户详情", permission: "admin:read" },
        },
        {
          path: "admin/style-templates",
          component: () => import("./views/style-templates/index.vue"),
          meta: { title: "风格模板", permission: "admin:config:write" },
        },
        {
          path: "admin/config",
          component: () => import("./views/config/index.vue"),
          meta: { title: "运营配置", permission: "admin:config:write" },
        },
      ],
    },
    {
      path: "/platform",
      component: () => import("./views/supply/SupplyHome.vue"),
      meta: { scope: "platform" },
    },
    {
      path: "/:pathMatch(.*)*",
      redirect: "/login",
    },
  ],
});

router.beforeEach(async (to) => {
  const auth = useAuthStore();
  const identity = useIdentityStore();

  if (to.meta.public) {
    if (to.path === "/login" && auth.isAuthenticated) {
      const subj = auth.subject;
      if (subj?.subject_scope === "tenant") return "/supply";
      if (subj?.subject_scope === "platform") return "/platform";
      return "/select-entry";
    }
    return true;
  }

  if (!auth.isAuthenticated) {
    return { path: "/login", query: { redirect: to.fullPath, client: to.query.client } };
  }

  if (!identity.me && !identity.loading) {
    await identity.loadIdentity();
  }

  if (to.meta.scope === "platform" && identity.subjectScope !== "platform") {
    return "/select-entry";
  }
  if (to.path.startsWith("/supply") && identity.subjectScope !== "tenant") {
    return "/select-entry";
  }

  const requiredPermission = to.meta.permission as string | undefined;
  if (requiredPermission && !identity.hasPermission(requiredPermission)) {
    return "/supply";
  }

  if (to.path === "/select-entry") {
    if (identity.subjectScope === "tenant") return "/supply";
    if (identity.subjectScope === "platform") return "/platform";
  }

  return true;
});

export default router;
