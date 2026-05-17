import { env } from "./config/env";

App({
  globalData: {
    apiBaseUrl: env.apiBaseUrl,
  },
});
