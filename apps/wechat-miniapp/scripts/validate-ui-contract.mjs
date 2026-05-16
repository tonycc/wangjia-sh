import { existsSync, readFileSync } from "node:fs";
import { join } from "node:path";

const root = process.cwd();

const requiredAssets = [
  "miniprogram/assets/images/login-hero.jpg",
  "miniprogram/assets/images/interior-modern.jpg",
  "miniprogram/assets/images/interior-natural.jpg",
  "miniprogram/assets/images/interior-urban.jpg",
  "miniprogram/assets/images/floorplan-a2.png",
  "miniprogram/assets/images/floorplan-b1.png",
  "miniprogram/assets/images/floorplan-c3.png",
];

const requiredGlobalClasses = [
  ".screen",
  ".soft-card",
  ".forest-button",
  ".muted-input",
  ".image-cover",
  ".floorplan-image",
];

const requiredPageSnippets = {
  "miniprogram/pages/lead-submit/index.wxml": [
    "为您提供更专业的设计建议",
    "提交专属咨询",
  ],
  "miniprogram/pages/login/index.wxml": [
    "WANGJIA AI INTERIOR",
    "让户型",
    "微信快捷登录",
  ],
  "miniprogram/pages/phone-bind/index.wxml": [
    "微信授权已成功",
    'open-type="getPhoneNumber"',
    "本地 mock 模式",
    "本次渲染免费次数",
    "确认并继续",
  ],
  "miniprogram/pages/plan-search/index.wxml": [
    "筛选户型",
    "匹配到",
    "下一步",
  ],
  "miniprogram/pages/render-result/index.wxml": [
    "部分空间渲染成功",
    "咨询设计师，优化方案",
    "返回首页",
  ],
  "miniprogram/pages/render-wait/index.wxml": [
    "正在为您生成理想的家",
    "当前空间",
  ],
  "miniprogram/pages/style-select/index.wxml": [
    "选择您喜欢的装修风格",
    "开始 AI 渲染（消耗 2 次）",
  ],
};

const forbiddenVisibleSnippets = [
  "酷家乐",
  "AppKey",
  "接口状态",
  "任务 ID",
  "planId",
  "/api/",
  "openid",
  "session_token",
  "AppSecret",
  "真实密钥",
];

const visiblePageFiles = Object.keys(requiredPageSnippets);
const failures = [];

function readText(relativePath) {
  return readFileSync(join(root, relativePath), "utf8");
}

for (const asset of requiredAssets) {
  if (!existsSync(join(root, asset))) {
    failures.push(`缺少素材: ${asset}`);
  }
}

const globalStyles = readText("miniprogram/app.wxss");
for (const className of requiredGlobalClasses) {
  if (!globalStyles.includes(className)) {
    failures.push(`全局样式缺少 ${className}`);
  }
}

for (const [file, snippets] of Object.entries(requiredPageSnippets)) {
  const source = readText(file);
  for (const snippet of snippets) {
    if (!source.includes(snippet)) {
      failures.push(`${file} 缺少关键文案: ${snippet}`);
    }
  }
}

for (const file of visiblePageFiles) {
  const source = readText(file);
  if (source.includes("screen-header") || source.includes("screen-title")) {
    failures.push(`${file} 不应包含内容区重复页面标题`);
  }
  for (const snippet of forbiddenVisibleSnippets) {
    if (source.includes(snippet)) {
      failures.push(`${file} 包含 C 端禁止外露文案: ${snippet}`);
    }
  }
}

const loginScript = readText("miniprogram/pages/login/index.ts");
if (loginScript.includes('redirectTo({ url: "/pages/phone-bind/index" })')) {
  failures.push("登录首页不应在 onLoad 自动跳过品牌登录页");
}
for (const snippet of ["wx.login", "wechatLogin", "phone_bound"]) {
  if (!loginScript.includes(snippet)) {
    failures.push(`登录首页脚本缺少真实微信登录链路: ${snippet}`);
  }
}

const loginPageConfig = readText("miniprogram/pages/login/index.json");
if (!loginPageConfig.includes('"navigationStyle": "custom"')) {
  failures.push("登录首页必须使用自定义全屏导航，避免默认导航栏压低品牌首屏");
}

const phoneBindMarkup = readText("miniprogram/pages/phone-bind/index.wxml");
const phoneBindScript = readText("miniprogram/pages/phone-bind/index.ts");
if (!phoneBindMarkup.includes('bindgetphonenumber="handleGetPhoneNumber"')) {
  failures.push("手机号绑定页缺少微信手机号授权事件绑定");
}
if (!phoneBindScript.includes("bindWechatPhone")) {
  failures.push("手机号绑定页脚本缺少微信手机号授权绑定接口调用");
}

if (failures.length > 0) {
  console.error("小程序 UI 契约验证失败:");
  for (const failure of failures) {
    console.error(`- ${failure}`);
  }
  process.exit(1);
}

console.log("小程序 UI 契约验证通过");
