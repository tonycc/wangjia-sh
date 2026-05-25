import { readFileSync } from "node:fs";
import { resolve } from "node:path";

const root = resolve(import.meta.dirname, "..");

const checks = [
  {
    file: "src/app.vue",
    required: [
      "isLoginRoute",
      "<router-view v-if=\"isLoginRoute\"",
      "ops-shell",
      "ops-sidebar",
      "ops-content",
      "ops-page-header",
      "Dashboard",
      "渲染任务",
      "风格模板",
      "线索管理",
      "用户列表",
      "配置中心",
    ],
  },
  {
    file: "src/api/client.ts",
    required: [
      "ADMIN_SESSION_STORAGE_KEY",
      "VITE_ADMIN_API_TOKEN",
      "setAdminSessionToken",
      "clearAdminSessionToken",
      "hasAdminCredential",
      "redirectToLoginAfterUnauthorized",
      "adminLogin",
      "getCurrentAdmin",
      "/api/v1/admin/auth/login",
      "/api/v1/admin/auth/me",
      "/api/v1/admin/config/quota",
      "/api/v1/admin/config/rendering",
      "/api/v1/admin/config/feature-flags",
      "/api/v1/admin/config/ai-providers",
      "/api/v1/admin/config/ai-providers/test",
      "/api/v1/admin/config/kujiale",
      "/api/v1/admin/config/kujiale/test",
      "headers.Authorization",
    ],
    forbidden: ["local-admin-token"],
  },
  {
    file: "src/router.ts",
    required: [
      "hasAdminCredential",
      "path: \"/login\"",
      "meta: { public: true }",
      "router.beforeEach",
      "query: { redirect: to.fullPath }",
      "getSafeRedirect",
      "/config/quota",
      "/config/rendering",
      "/config/feature-flags",
      "/config/ai-providers",
      "/config/kujiale",
    ],
  },
  {
    file: "src/views/login/index.vue",
    required: [
      "管理端登录",
      "用户名",
      "密码",
      "登录",
      "isSubmitting",
      "errorMessage",
      "adminLogin",
      "setAdminSessionToken",
      "router.replace(getRedirectPath())",
      "autocomplete=\"username\"",
      "autocomplete=\"current-password\"",
    ],
  },
  {
    file: "src/styles.css",
    required: [
      ".ops-page",
      ".ops-toolbar",
      ".filter-bar",
      ".metric-card",
      ".content-panel",
      ".data-table",
      ".sensitive-text",
    ],
  },
  {
    file: "src/views/dashboard/index.vue",
    forbidden: ["listAdminRenderJobs", "listAdminLeads", "listStyleTemplates"],
    required: [
      "运营概览",
      "后端聚合指标",
      "今日任务",
      "转化线索",
      "接口健康",
      "最近渲染任务",
      "最近咨询线索",
    ],
  },
  {
    file: "src/views/render-jobs/index.vue",
    required: ["筛选条件", "任务状态", "失败摘要", "创建时间", "更新时间", "耗时", "结果入口", "查看详情"],
  },
  {
    file: "src/views/render-jobs/detail.vue",
    required: [
      "任务排查",
      "操作边界",
      "创建时间",
      "更新时间",
      "状态时间线",
      "中间产物入口",
      "重试失败场景",
      "失败原因",
      "外部请求",
      "户型结构预览",
      "结构数据摘要",
      "渲染结果预览",
    ],
  },
  {
    file: "src/views/render-jobs/structure-preview.vue",
    required: ["空间", "墙体", "门窗", "结构件", "查看 mesh 原始快照"],
  },
  {
    file: "src/views/style-templates/index.vue",
    required: ["模板配置", "启用状态", "Prompt 摘要", "保存修改"],
  },
  {
    file: "src/views/leads/index.vue",
    required: ["线索跟进", "手机号脱敏", "跟进状态", "关联任务"],
  },
  {
    file: "src/views/leads/detail.vue",
    required: ["线索详情", "跟进状态", "跟进备注", "保存跟进", "关联渲染任务"],
  },
  {
    file: "src/views/users/index.vue",
    required: ["用户运营", "openid 摘要", "剩余额度", "手机号脱敏", "查看详情"],
  },
  {
    file: "src/views/users/detail.vue",
    required: ["用户详情", "绑定状态", "今日额度", "最近渲染任务", "最近咨询线索", "返回列表"],
  },
  {
    file: "src/views/config/quota.vue",
    required: ["免费额度配置", "每日免费渲染次数", "二次确认", "保存配置"],
  },
  {
    file: "src/views/config/rendering.vue",
    required: ["渲染策略配置", "任务队列后端", "AI 渲染模式", "二次确认", "保存配置"],
  },
  {
    file: "src/views/config/feature-flags.vue",
    required: ["运营开关配置", "咨询线索入口", "失败场景重试", "二次确认", "保存配置", "AI 供应商", "酷家乐接入"],
  },
  {
    file: "src/views/config/ai-providers.vue",
    required: ["AI 供应商", "密钥状态", "API Key 重置", "测试连接", "二次确认", "保存配置"],
  },
  {
    file: "src/views/config/kujiale.vue",
    required: ["酷家乐接入", "密钥状态", "App Key 重置", "App Secret 重置", "测试连接", "二次确认", "保存配置"],
  },
  {
    file: "vite.config.ts",
    required: ["VITE_API_PROXY_TARGET", "proxy", "\"/api\"", "\"/local-storage\""],
  },
];

const forbiddenFragments = ["sk-", "test-secret", "明文密钥", "完整密钥", "13800000000"];

const failures = [];

for (const check of checks) {
  const content = readFileSync(resolve(root, check.file), "utf8");
  for (const fragment of check.required) {
    if (!content.includes(fragment)) {
      failures.push(`${check.file} 缺少: ${fragment}`);
    }
  }

  for (const fragment of check.forbidden ?? []) {
    if (content.includes(fragment)) {
      failures.push(`${check.file} 不应包含临时聚合接口: ${fragment}`);
    }
  }

  for (const fragment of forbiddenFragments) {
    if (content.includes(fragment)) {
      failures.push(`${check.file} 不应包含敏感明文片段: ${fragment}`);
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
