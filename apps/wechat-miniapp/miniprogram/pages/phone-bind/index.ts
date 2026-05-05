import { bindPhone, getErrorMessage, getSession } from "../../services/api";

Page({
  data: {
    errorMessage: "",
    loading: false,
    phone: "13800000000",
  },

  onLoad() {
    if (!getSession()) {
      wx.redirectTo({ url: "/pages/login/index" });
    }
  },

  handlePhoneInput(event: WechatMiniprogram.Input) {
    this.setData({ phone: String(event.detail.value) });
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
      await bindPhone(phone);
      wx.navigateTo({ url: "/pages/plan-search/index" });
    } catch (error) {
      this.setData({
        errorMessage: getErrorMessage(error, "手机号绑定失败"),
      });
    } finally {
      this.setData({ loading: false });
    }
  },
});
