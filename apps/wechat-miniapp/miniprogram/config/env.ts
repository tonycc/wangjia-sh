type EnvConfig = {
  apiBaseUrl: string;
  pollingIntervalMs: number;
  renderWaitBudgetMs: number;
  subscribeMessageEnabled: boolean;
  subscribeMessageTemplateRenderDone: string;
};

const configs: Record<string, EnvConfig> = {
  develop: {
    apiBaseUrl: "http://127.0.0.1:8001",
    pollingIntervalMs: 3000,
    renderWaitBudgetMs: 120000,
    subscribeMessageEnabled: false,
    subscribeMessageTemplateRenderDone: "",
  },
  trial: {
    apiBaseUrl: "https://zhengyu.nat300.top",
    pollingIntervalMs: 3000,
    renderWaitBudgetMs: 120000,
    subscribeMessageEnabled: false,
    subscribeMessageTemplateRenderDone: "",
  },
  release: {
    apiBaseUrl: "https://zhengyu.nat300.top",
    pollingIntervalMs: 3000,
    renderWaitBudgetMs: 120000,
    subscribeMessageEnabled: true,
    subscribeMessageTemplateRenderDone: "",
  },
};

const envVersion: string = wx.getAccountInfoSync().miniProgram.envVersion ?? "develop";
export const env: EnvConfig = configs[envVersion] ?? configs.develop;
