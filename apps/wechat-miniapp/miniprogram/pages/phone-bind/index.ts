import {
  bindWechatPhone,
  getErrorMessage,
} from "../../services/api";
import { requireLogin, saveSessionPhone } from "../../services/session";

Page({
  data: {
    errorMessage: "",
    loading: false,
  },

  onLoad() {
    requireLogin();
  },

  async handleGetPhoneNumber(event: WechatMiniprogram.ButtonGetPhoneNumber) {
    const { code, errMsg } = event.detail;

    if (errMsg !== "getPhoneNumber:ok" || !code) {
      this.setData({ errorMessage: "需要授权手机号后继续" });
      return;
    }

    this.setData({
      errorMessage: "",
      loading: true,
    });

    try {
      const user = await bindWechatPhone(code);
      saveSessionPhone(user.phone ?? null);
      wx.reLaunch({ url: "/pages/plan-search/index" });
    } catch (error) {
      this.setData({
        errorMessage: getErrorMessage(error, "手机号授权失败"),
      });
    } finally {
      this.setData({ loading: false });
    }
  },

});
