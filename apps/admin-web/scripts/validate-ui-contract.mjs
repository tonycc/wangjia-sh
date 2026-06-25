import { readFileSync } from "node:fs";
import { resolve } from "node:path";

const root = resolve(import.meta.dirname, "..");

const checks = [
  {
    file: "src/app.vue",
    required: ["<router-view"],
  },
  {
    file: "src/api/client.ts",
    required: [
      "accessToken",
      "refreshToken",
      "setTokens",
      "clearTokens",
      "hasAuthCredential",
      "authLogin",
      "authRefresh",
      "authLogout",
      "authSelectTenant",
      "authSwitchEntry",
      "getIdentityMe",
      "listMySessions",
      "listTenantRoles",
      "createTenantRole",
      "updateTenantRole",
      "deleteTenantRole",
      "listTenantMembers",
      "setMemberRoles",
      // getTenantModules: 延后至平台模块授权 UI（增量 3）落地时再纳入契约
      "/api/v1/auth/login",
      "/api/v1/identity/me",
      "headers.Authorization",
    ],
    forbidden: ["local-admin-token"],
  },
  {
    file: "src/router.ts",
    required: [
      "useAuthStore",
      "useIdentityStore",
      "loadIdentity",
      "/login",
      "/select-tenant",
      // /select-entry: 登录期"入口选择"页（增量 2）尚未实现，落地时再纳入契约
      "/supply",
      "path: \"roles\"",
      "path: \"members\"",
      "path: \"sessions\"",
      "router.beforeEach",
      "hasPermission",
      "meta: { public: true }",
    ],
  },
  {
    file: "src/main.ts",
    required: ["createPinia", "pinia"],
  },
  {
    file: "src/views/auth/Login.vue",
    required: [
      "用户名",
      "密码",
      "登录",
      "isSubmitting",
      "errorMessage",
      "auth.login",
      "loadIdentity",
    ],
  },
  // EntrySelect.vue（登录期"入口选择"页，增量 2）尚未实现；落地时恢复此检查。
  // 当前平台/租户入口通过 /platform/login 与 /login 两条独立路由区分。
  {
    file: "src/views/auth/TenantSelect.vue",
    required: [
      "选择租户",
      "selectTenant",
    ],
  },
  {
    file: "src/views/identity/MySessions.vue",
    required: [
      "我的会话",
      "吊销",
      "listMySessions",
      "revokeMySession",
    ],
  },
  {
    file: "src/views/tenant-admin/RoleManagement.vue",
    required: [
      "角色管理",
      "新建角色",
      "listTenantRoles",
      "createTenantRole",
      "deleteTenantRole",
    ],
  },
  {
    file: "src/views/tenant-admin/MemberRoles.vue",
    required: [
      "成员管理",
      "listTenantMembers",
      "setMemberRoles",
    ],
  },
  {
    file: "src/layouts/SupplyLayout.vue",
    required: [
      "supply-layout",
      "supply-sidebar",
      "supply-main",
      "角色管理",
      "成员管理",
      "我的会话",
      "退出登录",
    ],
  },
  {
    file: "src/router.ts",
    required: [
      "path: \"projects\"",
      "projects/:id",
      "项目管理",
    ],
  },
  {
    file: "src/layouts/SupplyLayout.vue",
    required: [
      "项目管理",
      "项目列表",
      "/supply/projects",
    ],
  },
  {
    file: "src/layouts/SupplyLayout.vue",
    required: [
      "智能算量",
      "算量单列表",
      "/supply/quantities",
      "quantity:read",
    ],
  },
  {
    file: "src/views/quantity/QuantityList.vue",
    required: [
      "算量单列表",
      "项目名称或编号",
      "当前模型版本",
      "查看详情",
      "data-action=\"versions\"",
      "data-action=\"exports\"",
      "data-action=\"sync-failures\"",
      "el-table",
      "data-table",
      "el-alert",
    ],
    forbidden: ["<table"],
  },
  {
    file: "src/stores/quantity.ts",
    required: ["quantityRepository", "searchSkus"],
  },
  {
    file: "src/views/quantity/QuantityDetail.vue",
    required: [
      "方案总价",
      "按组件查看",
      "quantity-component-table",
      "名称 / 材质",
      "产品信息",
      "算量标签",
      "面积 (㎡)",
      "件数",
    ],
    forbidden: ["PartTable", "SkuMappingDialog", "ExportDialog", "SyncFailurePanel", "VersionCompare", "复制运营版本", "查看差异"],
  },
  {
    file: "src/views/quantity/QuantityMaterialMatching.vue",
    required: ["物料匹配", "指定运营版本", "PartTable", "SkuMappingDialog"],
  },
  {
    file: "src/views/quantity/QuantityVersionManagement.vue",
    required: ["版本管理", "版本列表", "物料匹配", "VersionCompare", "复制运营版本"],
  },
  {
    file: "src/views/quantity/QuantityExportManagement.vue",
    required: ["导出管理", "ExportDialog", "创建导出", "返回详情"],
  },
  {
    file: "src/views/quantity/QuantitySyncFailures.vue",
    required: ["同步异常", "SyncFailurePanel", "返回详情"],
  },
  {
    file: "src/views/quantity/PartTable.vue",
    required: [
      "匹配物料",
      "canReadPrices",
      "单价",
      "小计",
    ],
  },
  {
    file: "src/views/quantity/MaterialSummary.vue",
    required: ["材料汇总", "已匹配 SKU", "canReadPrices"],
  },
  {
    file: "src/views/quantity/FaceTable.vue",
    required: ["面级明细", "面积（㎡）", "材料标签"],
  },
  {
    file: "src/views/quantity/VersionCompare.vue",
    required: ["版本对比", "单价", "canReadPrices"],
  },
  {
    file: "src/views/quantity/SyncFailurePanel.vue",
    required: ["同步异常", "重试", "retriable"],
  },
  {
    file: "src/views/quantity/ExportDialog.vue",
    required: ["导出算量单", "包含价格", "导出记录"],
  },
  {
    file: "src/router.ts",
    required: [
      "path: \"quantities\"",
      "quantities/:id",
      "quantities/:id/material-matching",
      "quantities/:id/versions",
      "quantities/:id/exports",
      "quantities/:id/sync-failures",
      "quantity:read",
    ],
  },
  {
    file: "src/views/projects/ProjectList.vue",
    required: [
      "新建项目",
      "项目编号",
      "项目名称",
      "本期为模拟编号",
      "已更新本次会话中的项目数据",
    ],
  },
  {
    file: "src/views/projects/ProjectDetail.vue",
    required: [
      "项目基础信息",
      "SU 建模说明",
      "SketchUp",
    ],
  },
  {
    file: "src/styles.css",
    required: [
      ".ops-page",
      ".panel-actions",
      ".metric-card",
      ".content-panel",
    ],
  },
  {
    file: "vite.config.ts",
    required: ["VITE_API_PROXY_TARGET", "proxy", "\"/api\""],
    forbidden: ["\"/local-storage\""],
  },
];

const forbiddenFragments = ["sk-", "test-secret", "明文密钥", "完整密钥", "local-admin-token"];

const failures = [];

for (const check of checks) {
  let content;
  try {
    content = readFileSync(resolve(root, check.file), "utf8");
  } catch {
    failures.push(`${check.file} 文件不存在`);
    continue;
  }
  for (const fragment of check.required) {
    if (!content.includes(fragment)) {
      failures.push(`${check.file} 缺少: ${fragment}`);
    }
  }

  for (const fragment of check.forbidden ?? []) {
    if (content.includes(fragment)) {
      failures.push(`${check.file} 不应包含: ${fragment}`);
    }
  }

  for (const fragment of forbiddenFragments) {
    if (content.includes(fragment)) {
      failures.push(`${check.file} 不应包含敏感明文: ${fragment}`);
    }
  }
}

if (failures.length > 0) {
  console.error("管理端 UI 契约验证失败:");
  for (const failure of failures) {
    console.error(`- ${failure}`);
  }
  process.exit(1);
}

console.log("管理端 UI 契约验证通过");
