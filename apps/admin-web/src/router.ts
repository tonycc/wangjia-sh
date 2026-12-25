import { createRouter, createWebHistory } from "vue-router";
import { useAuthStore } from "./stores/auth";
import { useIdentityStore } from "./stores/identity";
import { loginRoles } from "./views/auth/loginRoles";

type RouteWithIdParam = { params: { id?: unknown } };

const quantityDetailPath = (route: RouteWithIdParam) => `/supply/quantities/${String(route.params.id || "")}`;
const quantityVersionPath = (route: RouteWithIdParam) => `/supply/quantities/${String(route.params.id || "")}/versions`;
const queryString = (value: unknown) => (typeof value === "string" ? value : undefined);

type RouteWithIdQuery = RouteWithIdParam & { query?: Record<string, unknown> };
const detailBackFrom = (route: RouteWithIdQuery) => queryString(route.query?.from);
const projectBackPath = (route: RouteWithIdQuery) => {
  const projectId = queryString(route.query?.projectId);
  if (detailBackFrom(route) !== "project" || !projectId) return undefined;
  const path = `/supply/projects/${encodeURIComponent(projectId)}`;
  const company = queryString(route.query?.company);
  return company ? { path, query: { company } } : path;
};
const supplierListPath = (route: { query?: Record<string, unknown> }) => (
  queryString(route.query?.category) === "design"
    ? "/supply/brand-parties/design"
    : "/supply/brand-parties/product"
);
const supplierListLabel = (route: { query?: Record<string, unknown> }) => (
  queryString(route.query?.category) === "design" ? "返回设计供应商" : "返回产品供应商"
);
const projectListTarget = (route: { query?: Record<string, unknown> }) => {
  const company = queryString(route.query?.company);
  return company ? { path: "/supply/projects", query: { company } } : "/supply/projects";
};
const quantityDetailBackLabel = (route: RouteWithIdQuery) => {
  const from = detailBackFrom(route);
  if (projectBackPath(route)) return "返回项目详情";
  if (from === "versions") return "返回版本管理";
  if (from === "sync-records") return "返回同步记录";
  return "返回算量列表";
};
const quantityDetailBackTo = (route: RouteWithIdQuery) => {
  const from = detailBackFrom(route);
  if (projectBackPath(route)) return projectBackPath(route)!;
  if (from === "versions") return quantityVersionPath(route);
  if (from === "sync-records") return "/supply/quantities/sync-records";
  return "/supply/quantities";
};

const router = createRouter({
  history: createWebHistory(import.meta.env.BASE_URL),
  routes: [
    {
      path: "/login",
      name: "login-home",
      component: () => import("./views/auth/RoleSelect.vue"),
      meta: { public: true, loginEntry: true },
    },
    ...loginRoles.map((role) => ({
      path: role.path,
      name: `${role.code}-login`,
      component: () => import("./views/auth/Login.vue"),
      meta: {
        public: true,
        loginEntry: true,
        clientId: role.clientId,
        loginRole: role.name,
        loginRoleCode: role.code,
      },
    })),
    {
      path: "/platform/login",
      redirect: (to) => ({ path: "/login/platform", query: to.query }),
    },
    {
      path: "/select-tenant",
      name: "tenant-select",
      component: () => import("./views/auth/TenantSelect.vue"),
      meta: { public: true },
    },
    {
      path: "/supply",
      component: () => import("./layouts/SupplyLayout.vue"),
      children: [
        {
          path: "",
          redirect: "/supply/admin",
        },
        {
          path: "sessions",
          component: () => import("./views/identity/MySessions.vue"),
          meta: { title: "我的会话" },
        },
        {
          path: "settings/profile",
          component: () => import("./views/tenant-admin/BasicInfo.vue"),
          meta: { title: "基础信息", permission: "tenant:profile:manage" },
        },
        {
          path: "settings/navigation",
          component: () => import("./views/tenant-admin/NavigationNames.vue"),
          meta: { title: "菜单管理", permission: "tenant:navigation:manage" },
        },
        {
          path: "settings/organization",
          component: () => import("./views/tenant-admin/OrganizationPage.vue"),
          meta: { title: "组织架构", permission: "tenant:organization:manage" },
        },
        {
          path: "settings/workflows",
          component: () => import("./views/tenant-admin/WorkflowList.vue"),
          meta: { title: "审批配置", permission: "workflow:config:manage" },
        },
        {
          // 新建供应商独立流程：query 携带 scope_id 与 copy（是否复制默认流程节点），保存后才创建
          path: "settings/workflows/new",
          component: () => import("./views/tenant-admin/WorkflowConfig.vue"),
          props: () => ({ definitionId: "" }),
          meta: {
            title: "新建审批流程",
            permission: "workflow:config:manage",
            backTo: { label: "返回审批配置", to: "/supply/settings/workflows" },
          },
        },
        {
          path: "settings/workflows/:definitionId",
          component: () => import("./views/tenant-admin/WorkflowConfig.vue"),
          props: (route) => ({ definitionId: String(route.params.definitionId || "") }),
          meta: {
            title: "审批流程配置",
            permission: "workflow:config:manage",
            backTo: { label: "返回审批配置", to: "/supply/settings/workflows" },
          },
        },
        {
          path: "permissions",
          component: () => import("./views/platform/PermissionCatalog.vue"),
          meta: { title: "权限目录", permission: "tenant:permission:read" },
        },
        {
          path: "roles",
          component: () => import("./views/tenant-admin/RoleManagement.vue"),
          meta: { title: "角色管理", permission: "tenant:role:manage" },
        },
        {
          path: "users",
          component: () => import("./views/tenant-admin/UserManagement.vue"),
          meta: { title: "用户管理", permission: "tenant:user:manage" },
        },
        // /supply/users/sessions — tenant user session management (differs from /supply/sessions which is the current user's own sessions)
        {
          path: "users/sessions",
          component: () => import("./views/tenant-admin/MemberSessions.vue"),
          meta: { title: "用户会话", permission: "tenant:session:manage" },
        },
        { path: "members", redirect: "/supply/users" },
        { path: "members/sessions", redirect: "/supply/users/sessions" },
        {
          path: "projects",
          component: () => import("./views/projects/ProjectList.vue"),
          meta: {
            title: "项目管理",
            navigationKey: "item:/supply/projects",
            permission: "project:read",
            module: "project",
            backTo: {
              label: "返回公司列表",
              to: "/supply/projects",
              show: (route: { query?: Record<string, unknown> }) => Boolean(queryString(route.query?.company)),
            },
          },
        },
        {
          path: "projects/:id/products",
          component: () => import("./views/projects/ProjectProductLibrary.vue"),
          props: (route) => ({ projectId: String(route.params.id || "") }),
          meta: {
            title: "项目产品库",
            permission: "project:read",
            module: "project",
            backTo: { label: "返回项目列表", to: projectListTarget },
          },
        },
        {
          path: "projects/:id",
          component: () => import("./views/projects/ProjectDetail.vue"),
          props: (route) => ({ projectId: route.params.id }),
          meta: {
            title: "项目详情",
            permission: "project:read",
            module: "project",
            backTo: { label: "返回项目列表", to: projectListTarget },
          },
        },
        {
          path: "quantities",
          component: () => import("./views/quantity/QuantityList.vue"),
          meta: { title: "算量单列表", permission: "quantity:read", module: "project" },
        },
        {
          path: "quantities/sync-records",
          component: () => import("./views/quantity/QuantitySyncRecords.vue"),
          meta: { title: "同步记录", permission: "quantity:sync:read", module: "project" },
        },
        {
          path: "quantities/sync-records/:recordId",
          component: () => import("./views/quantity/QuantitySyncRecordDetail.vue"),
          props: (route) => ({ recordId: String(route.params.recordId || "") }),
          meta: {
            title: "同步记录详情",
            permission: "quantity:sync:read",
            module: "project",
            backTo: {
              label: (route: RouteWithIdQuery) => projectBackPath(route) ? "返回项目详情" : "返回同步记录",
              to: (route: RouteWithIdQuery) => projectBackPath(route) || "/supply/quantities/sync-records",
            },
          },
        },
        {
          path: "quantities/:id",
          component: () => import("./views/quantity/QuantityDetail.vue"),
          props: (route) => ({
            sheetId: route.params.id,
            operationVersionId: queryString(route.query.operationVersionId),
          }),
          meta: {
            title: "算量单详情",
            permission: "quantity:read",
            module: "project",
            // 从版本管理进入时返回版本管理，否则返回算量列表
            backTo: { label: quantityDetailBackLabel, to: quantityDetailBackTo },
          },
        },
        {
          path: "quantities/:id/material-matching",
          component: () => import("./views/quantity/QuantityMaterialMatching.vue"),
          props: (route) => ({
            sheetId: route.params.id,
            operationVersionId: queryString(route.query.operationVersionId),
          }),
          meta: {
            title: "物料匹配",
            permission: "quantity:read",
            module: "project",
            backTo: { label: "返回版本管理", to: quantityVersionPath },
          },
        },
        {
          path: "quantities/:id/versions",
          component: () => import("./views/quantity/QuantityVersionManagement.vue"),
          props: (route) => ({ sheetId: route.params.id }),
          meta: {
            title: "版本管理",
            permission: "quantity:read",
            module: "project",
            backTo: { label: "返回算量列表", to: "/supply/quantities" },
          },
        },
        {
          path: "quantities/:id/exports",
          component: () => import("./views/quantity/QuantityExportManagement.vue"),
          props: (route) => ({ sheetId: route.params.id }),
          meta: {
            title: "导出管理",
            permission: "quantity:read",
            module: "project",
            backTo: { label: "返回算量详情", to: quantityDetailPath },
          },
        },
        {
          path: "brand-parties/product",
          component: () => import("./views/material/BrandPartyList.vue"),
          props: { category: "product" },
          meta: {
            title: "产品供应商",
            navigationKey: "item:/supply/brand-parties/product",
            permission: "brand_party:manage",
            module: "supplier",
          },
        },
        {
          path: "brand-parties/design",
          component: () => import("./views/material/BrandPartyList.vue"),
          props: { category: "design" },
          meta: {
            title: "设计供应商",
            navigationKey: "item:/supply/brand-parties/design",
            permission: "brand_party:manage",
            module: "supplier",
          },
        },
        {
          path: "brand-parties",
          redirect: "/supply/brand-parties/product",
        },
        {
          path: "brand-parties/:id",
          component: () => import("./views/material/BrandPartyDetail.vue"),
          meta: {
            title: "供应商详情",
            permission: "brand_party:manage",
            module: "supplier",
            backTo: { label: supplierListLabel, to: supplierListPath },
          },
        },
        {
          path: "supplier-accounts",
          component: () => import("./views/material/SupplierAccounts.vue"),
          meta: {
            title: "内部账号",
            navigationKey: "item:/supply/supplier-accounts",
            permission: "brand_party:account:own:manage",
            module: "supplier",
          },
        },
        {
          path: "materials/brand-parties",
          redirect: "/supply/brand-parties/product",
        },
        {
          path: "materials/brand-parties/:id",
          redirect: (to) => `/supply/brand-parties/${to.params.id}`,
        },
        {
          path: "materials/categories",
          component: () => import("./views/material/CategoryTree.vue"),
          meta: { title: "类目管理", permission: "material:category:manage", module: "material" },
        },
        {
          path: "materials/tags",
          component: () => import("./views/material/TagManagement.vue"),
          meta: { title: "标签管理", permission: "material:tag:manage", module: "material" },
        },
        {
          path: "materials/brands",
          component: () => import("./views/material/BrandList.vue"),
          meta: { title: "品牌管理", permission: "material:brand:manage", module: "material" },
        },
        {
          path: "materials/products",
          component: () => import("./views/material/ProductList.vue"),
          meta: {
            title: "产品管理",
            permission: ["material:product:manage", "material:write", "material:own:write"],
            module: "material",
          },
        },
        {
          path: "materials/reviews",
          component: () => import("./views/material/ProductReviewList.vue"),
          meta: { title: "产品审核", permission: "material:product:review", module: "material" },
        },
        {
          path: "materials/products/:id",
          component: () => import("./views/material/ProductDetail.vue"),
          meta: {
            title: "产品详情",
            permission: ["material:product:manage", "material:write", "material:own:write"],
            module: "material",
            backTo: { label: "返回产品管理", to: "/supply/materials/products" },
          },
        },
        {
          path: "admin",
          component: () => import("./views/dashboard/index.vue"),
          meta: { title: "概览", permission: "overview:read" },
        },
        {
          path: "admin/render-jobs",
          component: () => import("./views/render-jobs/index.vue"),
          meta: { title: "渲染任务", permission: "render:job:read", module: "render" },
        },
        {
          path: "admin/plan-layouts",
          component: () => import("./ops-layout/OpsLayoutPage.vue"),
          meta: { title: "户型布局", permission: "ops:plan_layout:write", module: "render" },
        },
        {
          path: "admin/plan-layouts/confirm",
          component: () => import("./ops-layout/OpsPlanConfirmPage.vue"),
          meta: { title: "确认户型", permission: "ops:plan_layout:write", module: "render", fullBleed: true },
        },
        {
          path: "admin/plan-layouts/edit",
          component: () => import("./ops-layout/OpsPlanEditPage.vue"),
          meta: { title: "编辑布局", permission: "ops:plan_layout:write", module: "render", fullBleed: true },
        },
        {
          path: "admin/render-jobs/:id",
          component: () => import("./views/render-jobs/detail.vue"),
          props: (route) => ({ jobId: route.params.id }),
          meta: {
            title: "任务详情",
            permission: "render:job:read",
            module: "render",
            backTo: { label: "返回任务列表", to: "/supply/admin/render-jobs" },
          },
        },
        {
          path: "admin/leads",
          component: () => import("./views/leads/index.vue"),
          meta: { title: "线索管理", permission: "admin:leads:write", module: "ops" },
        },
        {
          path: "admin/support",
          component: () => import("./views/support/SupportList.vue"),
          meta: {
            title: "客服工单",
            navigationKey: "item:/supply/admin/support",
            permission: "support:reply",
            module: "support",
          },
        },
        {
          path: "admin/support/:id",
          component: () => import("./views/support/SupportDetail.vue"),
          props: (route) => ({ ticketId: String(route.params.id || "") }),
          meta: {
            title: "工单详情",
            permission: "support:reply",
            module: "support",
            backTo: { label: "返回工单列表", to: "/supply/admin/support" },
          },
        },
        {
          path: "admin/leads/:id",
          component: () => import("./views/leads/detail.vue"),
          props: (route) => ({ leadId: route.params.id }),
          meta: {
            title: "线索详情",
            permission: "admin:leads:write",
            module: "ops",
            backTo: { label: "返回线索列表", to: "/supply/admin/leads" },
          },
        },
        {
          path: "admin/users",
          component: () => import("./views/users/index.vue"),
          meta: { title: "用户管理", permission: "admin:user:read", module: "ops" },
        },
        {
          path: "admin/users/:id",
          component: () => import("./views/users/detail.vue"),
          props: (route) => ({ userId: route.params.id }),
          meta: {
            title: "用户详情",
            permission: "admin:user:read",
            module: "ops",
            backTo: { label: "返回用户列表", to: "/supply/admin/users" },
          },
        },
        {
          path: "admin/style-templates",
          component: () => import("./views/style-templates/index.vue"),
          meta: { title: "设计风格", permission: "style:manage", module: "render" },
        },
        {
          path: "admin/config",
          component: () => import("./views/config/index.vue"),
          meta: { title: "运营配置", permission: "admin:config:write", module: ["render", "ops"] },
        },
        {
          path: "admin/config/sms",
          component: () => import("./views/config/SmsConfigPage.vue"),
          meta: { title: "短信配置", permission: "admin:config:write", module: ["render", "ops"] },
        },
      ],
    },
    {
      path: "/admin",
      component: () => import("./layouts/SupplyLayout.vue"),
      children: [
        {
          path: "design-assets",
          component: () => import("./views/design-assets/index.vue"),
          meta: { title: "3D 家具库", permission: "design_asset:read", module: "render" },
        },
        {
          path: "design-assets/:id",
          component: () => import("./views/design-assets/detail.vue"),
          props: (route) => ({ assetId: route.params.id }),
          meta: {
            title: "3D 家具详情",
            permission: "design_asset:read",
            module: "render",
            backTo: { label: "返回 3D 家具库", to: "/admin/design-assets" },
          },
        },
        {
          path: "plan-furniture",
          component: () => import("./views/plan-furniture/index.vue"),
          meta: { title: "2D 家具库", permission: "design_asset:read", module: "render" },
        },
      ],
    },
    {
      path: "/platform",
      component: () => import("./layouts/PlatformLayout.vue"),
      meta: { scope: "platform" },
      children: [
        {
          path: "",
          name: "platform-home",
          component: () => import("./views/platform/PlatformHome.vue"),
          meta: { title: "平台管理后台", scope: "platform" },
        },
        {
          path: "permissions",
          name: "platform-permission-catalog",
          component: () => import("./views/platform/PermissionCatalog.vue"),
          meta: {
            title: "权限目录",
            scope: "platform",
            permission: "platform:user:manage",
          },
        },
        {
          path: "style-templates",
          name: "platform-style-templates",
          component: () => import("./views/platform/StyleTemplates.vue"),
          meta: {
            title: "设计风格",
            scope: "platform",
            permission: "platform:style:manage",
          },
        },
      ],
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
    if (to.meta.loginEntry && auth.isAuthenticated) {
      return auth.subject?.subject_scope === "platform" ? "/platform" : "/supply/admin";
    }
    return true;
  }

  if (!auth.isAuthenticated) {
    const loginPath = to.path.startsWith("/platform") ? "/login/platform" : "/login";
    return { path: loginPath, query: { redirect: to.fullPath } };
  }

  if (!identity.me && !identity.loading) {
    await identity.loadIdentity();
  }

  if (to.meta.scope === "platform" && identity.subjectScope !== "platform") {
    return "/supply";
  }
  if ((to.path.startsWith("/supply") || to.path.startsWith("/admin")) && identity.subjectScope !== "tenant") {
    return "/platform";
  }

  const requiredModule = to.meta.module;
  const requiredModuleCodes = Array.isArray(requiredModule)
    ? requiredModule.filter((code): code is string => typeof code === "string")
    : typeof requiredModule === "string"
      ? [requiredModule]
      : [];
  if (requiredModuleCodes.length > 0 && !requiredModuleCodes.some((code) => identity.hasModule(code))) {
    const fallback = to.meta.scope === "platform" ? "/platform" : "/supply/admin";
    if (to.path === fallback) return true;
    return fallback;
  }

  const requiredPermission = to.meta.permission;
  const requiredCodes = Array.isArray(requiredPermission)
    ? requiredPermission.filter((code): code is string => typeof code === "string")
    : typeof requiredPermission === "string"
      ? [requiredPermission]
      : [];
  if (requiredCodes.length > 0 && !requiredCodes.some((code) => identity.hasPermission(code))) {
    const fallback = to.meta.scope === "platform" ? "/platform" : "/supply/admin";
    if (to.path === fallback) return true;
    return fallback;
  }

  return true;
});

export default router;
