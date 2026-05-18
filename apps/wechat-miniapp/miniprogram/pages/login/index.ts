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
    agreed: false,
    errorMessage: "",
    loading: false,
  },

  handleToggleAgreement() {
    this.setData({
      agreed: !this.data.agreed,
      errorMessage: "",
    });
  },

  handleOpenAgreement() {
    wx.navigateTo({ url: "/pages/user-agreement/index" });
  },

  handleOpenPrivacyPolicy() {
    wx.navigateTo({ url: "/pages/privacy-policy/index" });
  },

  async handleLogin() {
    if (!this.data.agreed) {
      this.setData({ errorMessage: "请先阅读并同意用户协议与隐私政策" });
      return;
    }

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

      if (session.phone_bound) {
        wx.switchTab({ url: "/pages/plan-search/index" });
      } else {
        wx.navigateTo({ url: "/pages/phone-bind/index" });
      }
    } catch (error) {
      this.setData({
        errorMessage: getErrorMessage(error, "微信登录失败，请稍后重试"),
      });
    } finally {
      this.setData({ loading: false });
    }
  },
});
