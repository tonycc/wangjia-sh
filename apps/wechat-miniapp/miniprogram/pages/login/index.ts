import {
  getErrorMessage,
  mockWechatLogin,
  wechatLogin,
  type AuthSession,
} from "../../services/api";
import { env } from "../../config/env";

function wxLogin(): Promise<string> {
  return new Promise((resolve, reject) => {
    wx.login({
      fail(error) {
        reject(new Error(error.errMsg || "微信登录失败，请稍后重试"));
      },
      success(result) {
        if (!result.code) {
          reject(new Error("微信登录失败，请稍后重试"));
          return;
        }

        resolve(result.code);
      },
    });
  });
}

Page({
  data: {
    errorMessage: "",
    loading: false,
  },

  async handleLogin() {
    this.setData({
      errorMessage: "",
      loading: true,
    });

    try {
      let session: AuthSession;

      if (env.wechatAuthMode === "real") {
        const code = await wxLogin();
        session = await wechatLogin(code);
      } else {
        session = await mockWechatLogin();
      }

      wx.navigateTo({
        url: session.phone_bound ? "/pages/plan-search/index" : "/pages/phone-bind/index",
      });
    } catch (error) {
      this.setData({
        errorMessage: getErrorMessage(error, "微信登录失败，请稍后重试"),
      });
    } finally {
      this.setData({ loading: false });
    }
  },
});
