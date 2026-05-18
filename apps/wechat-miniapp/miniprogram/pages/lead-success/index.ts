import { guardProtectedPage } from "../../services/session";

Page({
  data: {
    duplicated: false,
    errorMessage: "",
    jobId: "",
  },

  onLoad(options: Record<string, string | undefined>) {
    if (!guardProtectedPage({ requirePhoneBound: true })) {
      return;
    }

    this.setData({
      duplicated: options.duplicated === "1",
      jobId: options.jobId ? decodeURIComponent(options.jobId) : "",
    });
  },

  handleBackToResult() {
    if (!this.data.jobId) {
      this.setData({ errorMessage: "暂时无法返回效果图，请回到首页重新查看" });
      return;
    }

    wx.redirectTo({
      url: `/pages/render-result/index?jobId=${encodeURIComponent(this.data.jobId)}`,
    });
  },

  handleBackHome() {
    wx.reLaunch({ url: "/pages/plan-search/index" });
  },
});
