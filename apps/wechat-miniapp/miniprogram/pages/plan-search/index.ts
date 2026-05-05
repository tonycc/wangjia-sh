import type { FloorPlanSearchResult } from "../../services/api";
import { getErrorMessage, saveSelectedPlan, searchFloorplans } from "../../services/api";

Page({
  data: {
    city: "上海",
    community: "阳光花园",
    errorMessage: "",
    keyword: "",
    loading: false,
    plans: [] as FloorPlanSearchResult[],
    searched: false,
  },

  onLoad() {
    void this.handleSearch();
  },

  handleCityInput(event: WechatMiniprogram.Input) {
    this.setData({ city: String(event.detail.value) });
  },

  handleCommunityInput(event: WechatMiniprogram.Input) {
    this.setData({ community: String(event.detail.value) });
  },

  handleKeywordInput(event: WechatMiniprogram.Input) {
    this.setData({ keyword: String(event.detail.value) });
  },

  async handleSearch() {
    const city = this.data.city.trim();
    const community = this.data.community.trim();
    const keyword = this.data.keyword.trim();

    if (!city || !community) {
      this.setData({ errorMessage: "城市和小区不能为空" });
      return;
    }

    this.setData({
      errorMessage: "",
      loading: true,
      searched: true,
    });

    try {
      const plans = await searchFloorplans({
        city,
        community,
        keyword: keyword || undefined,
      });

      this.setData({ plans });
    } catch (error) {
      this.setData({
        errorMessage: getErrorMessage(error, "户型搜索失败"),
        plans: [],
      });
    } finally {
      this.setData({ loading: false });
    }
  },

  handleSelectPlan(event: WechatMiniprogram.TouchEvent) {
    const planId = String(event.currentTarget.dataset.planId ?? "");
    const plan = this.data.plans.find((item) => item.plan_id === planId);

    if (!plan) {
      this.setData({ errorMessage: "未找到所选户型" });
      return;
    }

    saveSelectedPlan(plan);
    wx.navigateTo({
      url: `/pages/style-select/index?planId=${encodeURIComponent(plan.plan_id)}`,
    });
  },
});
