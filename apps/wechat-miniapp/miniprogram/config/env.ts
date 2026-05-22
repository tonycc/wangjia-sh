export type WechatAuthMode = "mock" | "real";

export const env = {
  apiBaseUrl: "http://127.0.0.1:8001",
  pollingIntervalMs: 3000,
  renderWaitBudgetMs: 120000,
  subscribeMessageEnabled: false,
  subscribeMessageTemplateRenderDone: "",
  wechatAuthMode: "mock" as WechatAuthMode,
} as const;
