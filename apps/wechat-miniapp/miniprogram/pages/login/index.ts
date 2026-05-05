import { getErrorMessage, getSession, mockWechatLogin } from "../../services/api";

Page({
  data: {
    errorMessage: "",
    loading: false,
  },

  onLoad() {
    if (getSession()) {
      wx.redirectTo({ url: "/pages/phone-bind/index" });
    }
  },

  async handleLogin() {
    this.setData({
      errorMessage: "",
      loading: true,
    });

    try {
      await mockWechatLogin();
      wx.navigateTo({ url: "/pages/phone-bind/index" });
    } catch (error) {
      this.setData({
        errorMessage: getErrorMessage(error, "模拟登录失败"),
      });
    } finally {
      this.setData({ loading: false });
    }
  },
});
