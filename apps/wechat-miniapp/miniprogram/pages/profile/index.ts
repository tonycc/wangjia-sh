import {
  clearSession,
  getSession,
  getTodayQuota,
  listUserRenderJobs,
  type AuthSession,
} from "../../services/api";

function getAvatarLetter(session: AuthSession | null): string {
  return session ? "用" : "访";
}

function getUserName(session: AuthSession | null): string {
  if (!session) {
    return "点击登录";
  }

  return session.phone || "微信用户";
}

Page({
  data: {
    appointmentCountText: "—",
    avatarLetter: "?",
    dashboardLoading: false,
    designCountText: "—",
    favoriteCountText: "—",
    loggedIn: false,
    phoneVerified: false,
    dailyQuotaLimit: 0,
    quotaLoaded: false,
    remainingQuota: 0,
    showLoginSheet: false,
    statusBarHeight: 44,
    userName: "点击登录",
  },

  onLoad() {
    const { statusBarHeight } = wx.getWindowInfo();
    this.setData({ statusBarHeight });
  },

  onShow() {
    this.refreshSessionView();
    void this.refreshDashboard();
  },

  async onPullDownRefresh() {
    try {
      this.refreshSessionView();
      await this.refreshDashboard();
    } finally {
      wx.stopPullDownRefresh();
    }
  },

  dashboardRequestId: 0,

  handleUserTap() {
    if (!getSession()) {
      this.setData({ showLoginSheet: true });
    }
  },

  handleLoginSuccess() {
    this.setData({ showLoginSheet: false });
    this.refreshSessionView();
    void this.refreshDashboard();
  },

  handleLoginClose() {
    this.setData({ showLoginSheet: false });
  },

  handleUpgrade() {
    wx.showToast({ title: "会员功能开发中", icon: "none" });
  },

  handleGoDesigns() {
    if (!getSession()) {
      this.setData({ showLoginSheet: true });
      return;
    }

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
        this.dashboardRequestId += 1;
        clearSession();
        this.refreshSessionView();
        this.resetDashboard();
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

  resetDashboard() {
    this.setData({
      appointmentCountText: "—",
      dailyQuotaLimit: 0,
      dashboardLoading: false,
      designCountText: "—",
      favoriteCountText: "—",
      quotaLoaded: false,
      remainingQuota: 0,
    });
  },

  async refreshDashboard(): Promise<void> {
    const session = getSession();
    const requestId = this.dashboardRequestId + 1;
    this.dashboardRequestId = requestId;

    if (!session) {
      this.resetDashboard();
      return;
    }

    this.setData({ dashboardLoading: true });
    const [quotaResult, jobsResult] = await Promise.allSettled([
      getTodayQuota(),
      listUserRenderJobs(),
    ]);

    if (
      requestId !== this.dashboardRequestId ||
      getSession()?.user_id !== session.user_id
    ) {
      return;
    }

    const nextData: {
      dailyQuotaLimit?: number;
      dashboardLoading: boolean;
      designCountText: string;
      quotaLoaded: boolean;
      remainingQuota?: number;
    } = {
      dashboardLoading: false,
      designCountText:
        jobsResult.status === "fulfilled" ? String(jobsResult.value.length) : "—",
      quotaLoaded: quotaResult.status === "fulfilled",
    };

    if (quotaResult.status === "fulfilled") {
      nextData.dailyQuotaLimit = quotaResult.value.daily_limit;
      nextData.remainingQuota = quotaResult.value.remaining;
    }

    this.setData(nextData);
  },
});
