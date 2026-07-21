import {
  clearSession,
  getSession,
  getTodayQuota,
  type AuthSession,
} from "../../services/api";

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
    loggedIn: false,
    phoneVerified: false,
    dailyQuotaLimit: 0,
    quotaLoaded: false,
    remainingQuota: 0,
    statusBarHeight: 44,
    userName: "未登录",
  },

  onLoad() {
    const { statusBarHeight } = wx.getWindowInfo();
    this.setData({ statusBarHeight });
    this.refreshSessionView();
    void this.refreshQuota();
  },

  onShow() {
    this.refreshSessionView();
    void this.refreshQuota();
  },

  async onPullDownRefresh() {
    try {
      this.refreshSessionView();
      await this.refreshQuota();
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
    wx.showModal({
      title: "退出登录",
      content: "退出后需重新登录才能使用。",
      confirmText: "退出",
      confirmColor: "#D14B4B",
      success: (res) => {
        if (!res.confirm) return;
        clearSession();
        this.refreshSessionView();
        this.setData({ dailyQuotaLimit: 0, quotaLoaded: false, remainingQuota: 0 });
      },
    });
  },

  refreshSessionView() {
    const session = getSession();

    this.setData({
      avatarLetter: getAvatarLetter(session),
      loggedIn: !!session,
      phoneVerified: Boolean(session?.phone_bound),
      userName: getUserName(session),
    });
  },

  async refreshQuota(): Promise<void> {
    if (!getSession()) {
      this.setData({ dailyQuotaLimit: 0, quotaLoaded: false, remainingQuota: 0 });
      return;
    }
    try {
      const quota = await getTodayQuota();
      this.setData({
        dailyQuotaLimit: quota.daily_limit,
        quotaLoaded: true,
        remainingQuota: quota.remaining,
      });
    } catch {
      this.setData({ quotaLoaded: false });
    }
  },
});
