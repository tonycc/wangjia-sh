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
      "createTenantUser",
      "listPermissionCatalog",
      "setMemberRoles",
      "resetTenantMemberPassword",
      "updateTenantMember",
      "resetIdentityUserPassword",
      // getTenantModules: 延后至平台模块授权 UI（增量 3）落地时再纳入契约
      "/api/v1/auth/login",
      "/api/v1/identity/me",
      "headers.Authorization",
    ],
    forbidden: ["local-admin-token"],
  },
  {
    file: "src/api/client.ts",
    required: [
      "listAdminAiModels",
      "testAdminAiModelGeneration",
      "setAdminAiModelDefault",
      "/api/v1/admin/ai-models",
      "/api/v1/admin/ai-models/${encodeURIComponent(id)}/test-generation",
    ],
  },
  {
    file: "src/views/config/AiModelConfig.vue",
    required: [
      "AI 模型",
      "添加模型",
      "默认使用",
      "基础连接测试",
      "实际生成测试",
      "百炼 Token Plan",
    ],
  },
  {
    file: "src/views/render-jobs/detail.vue",
    required: [
      "结构快照 ID",
    ],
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
      "path: \"users\"",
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
      "登录账号",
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
      "吊销",
      "listMySessions",
      "revokeMySession",
    ],
  },
  {
    file: "src/views/tenant-admin/RoleManagement.vue",
    required: [
      "新建角色",
      "listTenantRoles",
      "createTenantRole",
      "deleteTenantRole",
      "formError",
      "submitting",
    ],
  },
  {
    file: "src/views/tenant-admin/UserManagement.vue",
    required: [
      "新增用户",
      "listTenantMembers",
      "createTenantUser",
      "updateTenantMember",
      "data-table",
      "filter-panel",
      "reset-user-password",
      "submit-edit-user",
    ],
    forbidden: ["<table"],
  },
  {
    file: "src/router.ts",
    required: [
      'title: "角色管理"',
      'title: "用户管理"',
      'title: "我的会话"',
      'title: "用户会话"',
      'title: "类目管理"',
      'title: "品牌管理"',
      'title: "产品管理"',
      'title: "权限目录"',
    ],
  },
  {
    file: "src/views/platform/PlatformHome.vue",
    required: ["platform-reset-user-password", "submit-platform-password-reset", "platform-edit-user"],
  },
  {
    file: "src/layouts/PlatformLayout.vue",
    required: [
      "平台概览",
      "权限目录",
      "/platform/permissions",
      "platform:user:manage",
      "退出登录",
    ],
  },
  {
    file: "src/views/platform/PermissionCatalog.vue",
    required: [
      "权限目录",
      "listPermissionCatalog",
      "搜索权限名称或 Code",
      "角色可分配",
      "系统角色",
      "自定义角色",
      "data-table",
      "filter-panel",
    ],
    forbidden: ["<table", "新建权限"],
  },
  {
    file: "src/layouts/SupplyLayout.vue",
    required: [
      "supply-layout",
      "supply-sidebar",
      "supply-main",
      "角色管理",
      "权限目录",
      "用户管理",
      "用户会话",
      "我的会话",
      "退出登录",
    ],
  },
  {
    file: "src/router.ts",
    required: [
      "path: \"projects\"",
      "projects/:id/products",
      "projects/:id",
      "项目管理",
      "project:read",
    ],
  },
  {
    file: "src/layouts/SupplyLayout.vue",
    required: [
      "项目管理",
      "项目列表",
      "/supply/projects",
      "project:read",
    ],
  },
  {
    file: "src/layouts/SupplyLayout.vue",
    required: [
      "算量单列表",
      "同步记录",
      "/supply/quantities",
      "/supply/quantities/sync-records",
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
      "el-table",
      "data-table",
      "el-alert",
    ],
    forbidden: ["<table"],
  },
  {
    file: "src/views/quantity/QuantitySyncRecords.vue",
    required: [
      "同步记录",
      "搜索项目编号、设计名称或设计师账号",
      "查看详情",
      "data-action=\"view-payload\"",
      "data-action=\"goto-sheet\"",
      "el-table",
      "data-table",
    ],
    forbidden: ["<table", "el-dialog"],
  },
  {
    file: "src/views/quantity/QuantitySyncRecordDetail.vue",
    required: [
      "同步记录详情",
      "原始数据",
      "查看原始推送 JSON",
      "quantity-component-table",
      "tree-toggle",
    ],
    forbidden: ["el-table"],
  },
  {
    file: "src/stores/quantity.ts",
    required: ["quantityRepository", "savePart", "requestExport"],
  },
  {
    file: "src/views/quantity/QuantityDetail.vue",
    required: ["方案总价", "算量明细", "quantity-component-table", "组件名称", "算量项", "数量", "单位", "匹配产品", "version-select"],
    forbidden: ["PartTable", "ExportDialog", "VersionCompare", "复制运营版本", "查看差异"],
  },
  {
    file: "src/views/quantity/QuantityMaterialMatching.vue",
    required: ["PartTable", "materialStore", "部品清单"],
  },
  {
    file: "src/views/quantity/QuantityVersionManagement.vue",
    required: ["物料匹配", "VersionCompare", "复制运营版本", "对比所选版本", "物料匹配进度", "发布", "el-dialog"],
  },
  {
    file: "src/views/quantity/QuantityExportManagement.vue",
    required: ["导出管理", "ExportDialog", "创建导出", "返回详情"],
  },
  {
    file: "src/views/quantity/PartTable.vue",
    required: [
      "物料",
      "el-popover",
      "ProductPicker",
      "canReadPrices",
      "单价",
      "小计",
    ],
  },
  {
    file: "src/views/quantity/ProductPicker.vue",
    required: [
      "searchProducts",
      "el-input",
      "el-option",
      "el-pagination",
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
    required: ["单价", "canReadPrices", "diff-table"],
  },
  {
    file: "src/views/quantity/ExportDialog.vue",
    required: ["导出算量单", "包含价格", "导出记录"],
  },
  {
    file: "src/router.ts",
    required: [
      "path: \"quantities\"",
      "quantities/sync-records",
      "quantities/sync-records/:recordId",
      "quantities/:id",
      "quantities/:id/material-matching",
      "quantities/:id/versions",
      "quantities/:id/exports",
      "quantity:read",
    ],
  },
  {
    file: "src/views/projects/ProjectList.vue",
    required: [
      "新建项目",
      "项目编号",
      "项目名称",
      "系统自动生成，可手动修改",
      "项目已创建",
      "项目已更新",
    ],
    forbidden: [
      "客户名称",
      "负责设计师",
      "联系电话",
      "备注（选填）",
      "已更新本次会话中的项目数据",
    ],
  },
  {
    file: "src/views/projects/ProjectDetail.vue",
    required: [
      "<ProjectQuantityInfo",
      "项目基础信息",
      "平台产品库",
      "产品编号",
      "产品名称",
      "类目",
      "品牌",
      "标签",
    ],
  },
  {
    file: "src/views/projects/ProjectQuantityInfo.vue",
    required: ["同步信息", "算量单信息", "项目产品库", "<el-tabs", "data-action=\"project-sync-detail\"", "<QuantityDetail", "embedded", "quantity:read"],
    forbidden: ["<table"],
  },
  {
    file: "src/views/projects/ProjectProductLibrary.vue",
    required: [
      "项目产品库",
      "添加产品",
      "批量添加产品",
      "批量添加",
      "编辑",
      "项目产品编码",
      "产品编号",
      "一级类目",
      "二级类目",
      "类目",
      "品牌",
      "标签",
      "项目产品编号",
      "项目产品编号已更新",
    ],
  },
  {
    file: "src/views/design-assets/index.vue",
    required: [
      "源模型（FBX/OBJ/ZIP）",
      "createDesignAssetSourceUploadIntent",
      "uploadDesignAssetSourceFile",
      "completeDesignAssetSourceUpload",
      "getDesignAssetSemanticCategories",
      "资产编码由系统自动生成",
      "长、宽、高将在源模型转换后自动识别",
      "小程序",
      "AI",
    ],
    forbidden: [
      "uploadDesignAssetLod",
      "delivery-upload-grid",
      "form.code",
      "form.width_mm",
      "form.depth_mm",
      "form.height_mm",
    ],
  },
  {
    file: "src/views/design-assets/detail.vue",
    alsoRead: ["src/views/design-assets/labels.ts"],
    required: [
      "资产预览",
      "3D 标准预览",
      "审核通过并发布",
      "技术信息",
      "自动派生任务",
      "小程序交付",
      "preview_lod1",
      "ai_control",
      "design_asset:review",
      "retryDesignAssetDerivationJob",
      "data-action=\"retry-derivation\"",
      "data-action=\"open-review-pass\"",
      "data-action=\"submit-review\"",
      "派生产物指标",
      "自动检查报告",
    ],
    forbidden: ["uploadDesignAssetLod", "生产对象存储：MinIO"],
  },
  {
    file: "src/router.ts",
    required: [
      "path: \"materials/reviews\"",
      "产品审核",
      "material:product:review",
      "path: \"settings/workflows\"",
      "path: \"settings/workflows/:definitionId\"",
      "审批配置",
      "workflow:config:manage",
    ],
  },
  {
    file: "src/layouts/SupplyLayout.vue",
    required: [
      "item:/supply/materials/reviews",
      "item:/supply/settings/workflows",
      "产品审核",
      "审批配置",
      "nav-badge",
      "refreshPendingCount",
    ],
  },
  {
    file: "src/api/workflow.ts",
    required: [
      "/api/v1/workflows/definitions/",
      "/api/v1/workflows/instances/in-flight",
      "/api/v1/workflows/tasks",
      "/api/v1/workflows/tasks/batch-action",
      "/withdraw",
      "/reassign",
    ],
  },
  {
    file: "src/views/material/ProductList.vue",
    required: [
      "status-tabs",
      "已上架",
      "草稿",
      "待审核",
      "已驳回",
      "已下架",
      "data-action=\"submit-drafts\"",
      "data-action=\"submit-import-batch\"",
      "ApprovalBatchPanel",
      "canEditProduct",
    ],
    forbidden: ["<table"],
  },
  {
    file: "src/views/material/ApprovalBatchPanel.vue",
    required: ["data-table", "批次号", "撤回整批", "重新提交", "BatchDetailDrawer"],
    forbidden: ["<table"],
  },
  {
    file: "src/views/material/ProductReviewList.vue",
    required: [
      "ops-page",
      "status-tabs",
      "待我审核",
      "我已审核",
      "全部批次",
      "data-table",
      "批量整批通过",
      "批量整批驳回",
      "BatchReviewDrawer",
    ],
    forbidden: ["<table"],
  },
  {
    file: "src/views/material/BatchReviewDrawer.vue",
    required: ["size=\"760px\"", "整批通过", "确认部分通过", "整批驳回", "TASK_ALREADY_HANDLED"],
    forbidden: ["<table"],
  },
  {
    file: "src/views/material/BatchDetailDrawer.vue",
    required: ["size=\"760px\"", "撤回整批", "重新提交选中"],
    forbidden: ["<table"],
  },
  {
    file: "src/views/tenant-admin/WorkflowList.vue",
    required: [
      "ops-page",
      "filter-panel",
      "产品上架审批流程",
      "data-table",
      "data-action=\"create-flow\"",
      "data-action=\"edit-flow\"",
      "WorkflowInFlightPanel",
    ],
    forbidden: ["<table"],
  },
  {
    file: "src/views/tenant-admin/WorkflowConfig.vue",
    required: [
      "ops-page",
      "data-action=\"save-workflow\"",
      "data-field=\"node-users\"",
      "onBeforeRouteLeave",
    ],
    forbidden: ["<table"],
  },
  {
    file: "src/views/tenant-admin/WorkflowInFlightPanel.vue",
    required: [
      "在途批次监控与转交",
      "data-table",
      "data-action=\"reassign\"",
      "data-field=\"reassign-users\"",
    ],
    forbidden: ["<table"],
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
  // 文案可能抽取到同目录的辅助文件（如 labels.ts），合并后一并校验
  for (const extra of check.alsoRead ?? []) {
    try {
      content += "\n" + readFileSync(resolve(root, extra), "utf8");
    } catch {
      failures.push(`${extra} 文件不存在`);
    }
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
