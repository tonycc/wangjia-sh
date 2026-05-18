import {
  bindPhone,
  bindWechatPhone,
  getErrorMessage,
} from "../../services/api";
import { env } from "../../config/env";
import { requireLogin, saveSessionPhone } from "../../services/session";

Page({
  data: {
    errorMessage: "",
    isRealAuthMode: env.wechatAuthMode === "real",
    loading: false,
    phone: "13800000000",
  },

  onLoad() {
    requireLogin();
  },

  handlePhoneInput(event: WechatMiniprogram.Input) {
    this.setData({ phone: String(event.detail.value) });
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

  async handleSubmit() {
    const phone = this.data.phone.trim();

    if (!/^1\d{10}$/.test(phone)) {
      this.setData({ errorMessage: "请输入 11 位手机号" });
      return;
    }

    this.setData({
      errorMessage: "",
      loading: true,
    });

    try {
      const user = await bindPhone(phone);
      saveSessionPhone(user.phone ?? null);
      wx.reLaunch({ url: "/pages/plan-search/index" });
    } catch (error) {
      this.setData({
        errorMessage: getErrorMessage(error, "手机号绑定失败"),
      });
    } finally {
      this.setData({ loading: false });
    }
  },
});
