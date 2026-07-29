import { SHOWCASE_CASES } from "../../data/showcase-cases";
import { getSession } from "../../services/session";

Page({
  data: {
    cases: SHOWCASE_CASES,
    pendingAction: "" as "" | "floorplan" | "measure",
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

    this.setData({ pendingAction: "floorplan", showLoginSheet: true });
  },

  handleLoginSuccess() {
    const pendingAction = this.data.pendingAction;
    this.setData({ pendingAction: "", showLoginSheet: false });
    if (pendingAction === "measure") {
      wx.navigateTo({ url: "/pages/lead-submit/index" });
      return;
    }
    wx.reLaunch({ url: "/pages/plan-search/index" });
  },

  handleLoginClose() {
    this.setData({ pendingAction: "", showLoginSheet: false });
  },

  handleActionTap(event: WechatMiniprogram.TouchEvent) {
    const key = String(event.currentTarget.dataset.key ?? "");

    switch (key) {
      case "floorplan":
        if (!getSession()) {
          this.setData({ pendingAction: "floorplan", showLoginSheet: true });
          return;
        }
        wx.reLaunch({ url: "/pages/plan-search/index" });
        break;
      case "measure":
        if (!getSession()) {
          this.setData({ pendingAction: "measure", showLoginSheet: true });
          return;
        }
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
