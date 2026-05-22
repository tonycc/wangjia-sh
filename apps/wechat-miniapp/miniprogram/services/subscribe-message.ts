import { env } from "../config/env";

export function requestRenderDoneSubscription(): Promise<void> {
  if (
    !env.subscribeMessageEnabled ||
    !env.subscribeMessageTemplateRenderDone ||
    !wx.requestSubscribeMessage
  ) {
    return Promise.resolve();
  }

  return new Promise((resolve) => {
    wx.requestSubscribeMessage({
      tmplIds: [env.subscribeMessageTemplateRenderDone],
      complete() {
        resolve();
      },
    });
  });
}
