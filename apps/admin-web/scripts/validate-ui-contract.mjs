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
      "报价管理",
      "quote:read",
    ],
  },
  {
    file: "src/router.ts",
    required: [
      "quote/list",
      "quote/:id",
      "quote:read",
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
    file: "src/api/quote.ts",
    required: [
      "MapSkuRequest",
      "sku_id",
      "CreateExportRequest",
      "ExportStatusResponse",
      "/api/v1/supply/quotes",
      "/bom/",
      "/mapping",
      "/exports",
    ],
  },
  {
    file: "src/views/quote/SkuMappingDialog.vue",
    required: [
      "选择材料 SKU",
      "请输入关键词搜索材料",
      "未找到匹配的材料",
      "确认映射",
      "searchMaterials",
    ],
  },
  {
    file: "src/views/quote/ExportDialog.vue",
    required: [
      "导出报价单",
      "selectedFormat",
      "selectedTemplate",
      "requestExport",
      "pollExportStatus",
    ],
  },
  {
    file: "src/views/quote/QuoteDetail.vue",
    required: [
      "quote:export",
      "ExportDialog",
      "导出",
    ],
  },
  {
    file: "src/views/quote/BomTable.vue",
    required: [
      "SkuMappingDialog",
      "映射",
    ],
  },
  {
    file: "src/stores/quote.ts",
    required: [
      "mapBomToSku",
      "requestExport",
      "pollExportStatus",
      "exportJobs",
      "mappingLoading",
      "exportLoading",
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
