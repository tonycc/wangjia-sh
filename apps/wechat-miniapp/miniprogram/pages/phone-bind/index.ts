import {
  bindWechatPhone,
  getErrorMessage,
  getTodayQuota,
  type QuotaSummary,
} from "../../services/api";
import { requireLogin, saveSessionPhone } from "../../services/session";

Page({
  data: {
    errorMessage: "",
    loading: false,
    quota: null as QuotaSummary | null,
  },

  onLoad() {
    requireLogin();
    void this.loadQuota();
  },

  async loadQuota(): Promise<void> {
    try {
      this.setData({ quota: await getTodayQuota() });
    } catch {
      // 绑定手机号仍可继续，额度在后续页面重新拉取
    }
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
