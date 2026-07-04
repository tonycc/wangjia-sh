type EnvConfig = {
  apiBaseUrl: string;
  // 非空时启用 dev-login 快捷登录（仅 develop 环境；后端在非 local 环境返回 404）
  devLoginOpenid: string;
  devLoginPhone: string;
  pollingIntervalMs: number;
  renderWaitBudgetMs: number;
  subscribeMessageEnabled: boolean;
  subscribeMessageTemplateRenderDone: string;
};

const configs: Record<string, EnvConfig> = {
  develop: {
    apiBaseUrl: "http://127.0.0.1:8001",
    devLoginOpenid: "dev-test-user",
    devLoginPhone: "13800138000",
    pollingIntervalMs: 3000,
    renderWaitBudgetMs: 120000,
    subscribeMessageEnabled: false,
    subscribeMessageTemplateRenderDone: "",
  },
  trial: {
    apiBaseUrl: "https://zhengyu.nat300.top",
    devLoginOpenid: "",
    devLoginPhone: "",
    pollingIntervalMs: 3000,
    renderWaitBudgetMs: 120000,
    subscribeMessageEnabled: false,
    subscribeMessageTemplateRenderDone: "",
  },
  release: {
    apiBaseUrl: "https://zhengyu.nat300.top",
    devLoginOpenid: "",
    devLoginPhone: "",
    pollingIntervalMs: 3000,
    renderWaitBudgetMs: 120000,
    subscribeMessageEnabled: true,
    subscribeMessageTemplateRenderDone: "",
  },
};

const envVersion: string = wx.getAccountInfoSync().miniProgram.envVersion ?? "develop";
export const env: EnvConfig = configs[envVersion] ?? configs.develop;
