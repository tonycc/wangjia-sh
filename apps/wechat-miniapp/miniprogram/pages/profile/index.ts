import { clearSession, getSession, type AuthSession } from "../../services/api";
import { guardProtectedPage } from "../../services/session";

function getAccountMark(session: AuthSession | null): string {
  if (!session?.user_id) {
    return "未登录";
  }

  return `账号尾号 ${session.user_id.slice(-4)}`;
}

Page({
  data: {
    accountMark: "未登录",
    accountStatus: "未登录",
    phoneStatus: "未绑定",
  },

  onLoad() {
    if (!guardProtectedPage({ requirePhoneBound: true })) {
      return;
    }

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

  handleGoHome() {
    wx.reLaunch({ url: "/pages/plan-search/index" });
  },

  handleGoTasks() {
    wx.reLaunch({ url: "/pages/task-list/index" });
  },

  handleOpenAgreement() {
    wx.navigateTo({ url: "/pages/user-agreement/index" });
  },

  handleOpenPrivacyPolicy() {
    wx.navigateTo({ url: "/pages/privacy-policy/index" });
  },

  handleLogout() {
    clearSession();
    wx.reLaunch({ url: "/pages/login/index" });
  },

  refreshSessionView() {
    const session = getSession();

    this.setData({
      accountMark: getAccountMark(session),
      accountStatus: session ? "已登录" : "未登录",
      phoneStatus: session?.phone_bound ? "已验证" : "未绑定",
    });
  },
});
