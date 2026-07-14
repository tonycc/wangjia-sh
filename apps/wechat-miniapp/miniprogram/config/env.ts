type EnvConfig = {
  apiBaseUrl: string;
  // 非空时启用 dev-login 快捷登录（仅 develop 环境；后端在非 local 环境返回 404）
  devLoginOpenid: string;
  devLoginPhone: string;
  // 真实家具 glTF 模型库的 COS 目录前缀(结尾带 /);拼 <base><file>.glb
  furnitureModelBaseUrl: string;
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
    furnitureModelBaseUrl:
      "https://wj-control-pic-1255807932.cos.ap-guangzhou.myqcloud.com/models/",
    pollingIntervalMs: 3000,
    renderWaitBudgetMs: 120000,
    subscribeMessageEnabled: false,
    subscribeMessageTemplateRenderDone: "",
  },
  trial: {
    apiBaseUrl: "https://zhengyu.nat300.top",
    devLoginOpenid: "",
    devLoginPhone: "",
    furnitureModelBaseUrl:
      "https://wj-control-pic-1255807932.cos.ap-guangzhou.myqcloud.com/models/",
    pollingIntervalMs: 3000,
    renderWaitBudgetMs: 120000,
    subscribeMessageEnabled: false,
    subscribeMessageTemplateRenderDone: "",
  },
  release: {
    apiBaseUrl: "https://zhengyu.nat300.top",
    devLoginOpenid: "",
    devLoginPhone: "",
    furnitureModelBaseUrl:
      "https://wj-control-pic-1255807932.cos.ap-guangzhou.myqcloud.com/models/",
    pollingIntervalMs: 3000,
    renderWaitBudgetMs: 120000,
    subscribeMessageEnabled: true,
    subscribeMessageTemplateRenderDone: "",
  },
};

const envVersion: string = wx.getAccountInfoSync().miniProgram.envVersion ?? "develop";
export const env: EnvConfig = configs[envVersion] ?? configs.develop;
