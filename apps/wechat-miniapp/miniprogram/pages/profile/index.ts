import { clearSession, getSession, type AuthSession } from "../../services/api";
import { guardProtectedPage } from "../../services/session";

function getAvatarLetter(session: AuthSession | null): string {
  return session?.user_id ? "林" : "?";
}

function getUserName(session: AuthSession | null): string {
  return session?.user_id ? "林女士" : "未登录";
}

Page({
  data: {
    appointmentCount: 3,
    avatarLetter: "?",
    designCount: 12,
    favoriteCount: 8,
    phoneVerified: false,
    remainingQuota: 8,
    statusBarHeight: 44,
    userName: "未登录",
  },

  onLoad() {
    if (!guardProtectedPage({ requirePhoneBound: true })) {
      return;
    }

    const { statusBarHeight } = wx.getWindowInfo();
    this.setData({ statusBarHeight });
    this.refreshSessionView();
  },

  onShow() {
    if (!guardProtectedPage({ requirePhoneBound: true })) {
      return;
    }

    this.refreshSessionView();
  },

  onPullDownRefresh() {
    if (!guardProtectedPage({ requirePhoneBound: true })) {
      wx.stopPullDownRefresh();
      return;
    }

    try {
      this.refreshSessionView();
    } finally {
      wx.stopPullDownRefresh();
    }
  },

  handleUpgrade() {
    wx.showToast({ title: "会员功能开发中", icon: "none" });
  },

  handleGoDesigns() {
    wx.reLaunch({ url: "/pages/task-list/index" });
  },

  handleGoFavorites() {
    wx.showToast({ title: "收藏功能开发中", icon: "none" });
  },

  handleGoAppointments() {
    wx.showToast({ title: "预约记录开发中", icon: "none" });
  },

  handleGoQuotes() {
    wx.showToast({ title: "报价单开发中", icon: "none" });
  },

  handleLogout() {
    clearSession();
    wx.reLaunch({ url: "/pages/login/index" });
  },

  refreshSessionView() {
    const session = getSession();

    this.setData({
      avatarLetter: getAvatarLetter(session),
      phoneVerified: Boolean(session?.phone_bound),
      userName: getUserName(session),
    });
  },
});
