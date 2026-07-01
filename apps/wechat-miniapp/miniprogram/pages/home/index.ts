import { SHOWCASE_CASES } from "../../data/showcase-cases";
import { getSession } from "../../services/session";

Page({
  data: {
    cases: SHOWCASE_CASES,
    showLoginSheet: false,
    statusBarHeight: 44,
  },

  onLoad() {
    const { statusBarHeight } = wx.getWindowInfo();
    this.setData({ statusBarHeight });
  },

  handleGenerate() {
    if (getSession()) {
      wx.reLaunch({ url: "/pages/plan-search/index" });
      return;
    }

    this.setData({ showLoginSheet: true });
  },

  handleLoginSuccess() {
    this.setData({ showLoginSheet: false });
    wx.reLaunch({ url: "/pages/plan-search/index" });
  },

  handleLoginClose() {
    this.setData({ showLoginSheet: false });
  },

  handleActionTap(event: WechatMiniprogram.TouchEvent) {
    const key = String(event.currentTarget.dataset.key ?? "");

    switch (key) {
      case "floorplan":
        if (!getSession()) {
          this.setData({ showLoginSheet: true });
          return;
        }
        wx.reLaunch({ url: "/pages/plan-search/index" });
        break;
      case "measure":
        wx.navigateTo({ url: "/pages/lead-submit/index" });
        break;
      default:
        wx.showToast({ title: "功能开发中", icon: "none" });
    }
  },

  handleViewMore() {
    wx.reLaunch({ url: "/pages/task-list/index" });
  },

  handleCaseTap(event: WechatMiniprogram.TouchEvent) {
    const id = String(event.currentTarget.dataset.id ?? "");
    if (id) {
      wx.navigateTo({ url: `/pages/case-detail/index?id=${encodeURIComponent(id)}` });
    }
  },
});
