import { SHOWCASE_CASES } from "../../data/showcase-cases";
import { guardProtectedPage } from "../../services/session";

Page({
  data: {
    cases: SHOWCASE_CASES,
    statusBarHeight: 44,
  },

  onLoad() {
    guardProtectedPage({ requirePhoneBound: true });
    const { statusBarHeight } = wx.getWindowInfo();
    this.setData({ statusBarHeight });
  },

  handleGenerate() {
    wx.reLaunch({ url: "/pages/plan-search/index" });
  },

  handleActionTap(event: WechatMiniprogram.TouchEvent) {
    const key = String(event.currentTarget.dataset.key ?? "");

    switch (key) {
      case "floorplan":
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
