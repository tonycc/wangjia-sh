import type { FloorPlanSearchResult } from "../../services/api";
import { getErrorMessage, saveSelectedPlan, searchFloorplans } from "../../services/api";
import { guardProtectedPage } from "../../services/session";

type FloorPlanView = FloorPlanSearchResult & {
  floorplanImage: string;
};

const FLOORPLAN_IMAGES = [
  "/assets/images/floorplan-a2.png",
  "/assets/images/floorplan-b1.png",
  "/assets/images/floorplan-c3.png",
];

function toApiCity(city: string): string {
  return city.replace(/市$/, "");
}

function matchesRoom(plan: FloorPlanSearchResult, selectedRoom: string): boolean {
  return selectedRoom === "不限" || plan.room_summary.includes(selectedRoom);
}

function matchesArea(plan: FloorPlanSearchResult, selectedAreaRange: string): boolean {
  if (selectedAreaRange === "不限") {
    return true;
  }

  if (selectedAreaRange === "120+") {
    return plan.area_square_meters >= 120;
  }

  const [min, max] = selectedAreaRange.split("-").map(Number);
  return plan.area_square_meters >= min && plan.area_square_meters <= max;
}

function toPlanViews(plans: FloorPlanSearchResult[]): FloorPlanView[] {
  return plans.map((plan, index) => ({
    ...plan,
    floorplanImage: FLOORPLAN_IMAGES[index % FLOORPLAN_IMAGES.length],
  }));
}

Page({
  data: {
    allPlans: [] as FloorPlanView[],
    areaRanges: ["不限", "80-100", "100-120", "120+"],
    city: "上海市",
    community: "阳光花园",
    errorMessage: "",
    loading: false,
    plans: [] as FloorPlanView[],
    roomOptions: ["不限", "2室", "3室", "4室"],
    searched: false,
    selectedAreaRange: "不限",
    selectedPlanKey: "",
    selectedRoom: "不限",
  },

  onLoad() {
    if (!guardProtectedPage({ requirePhoneBound: true })) {
      return;
    }

    void this.handleSearch();
  },

  async onPullDownRefresh() {
    if (!guardProtectedPage({ requirePhoneBound: true })) {
      wx.stopPullDownRefresh();
      return;
    }

    try {
      await this.handleSearch();
    } finally {
      wx.stopPullDownRefresh();
    }
  },

  handleCityTap() {
    const city = this.data.city === "上海市" ? "深圳市" : "上海市";
    this.setData({ city }, () => {
      void this.handleSearch();
    });
  },

  handleCommunityInput(event: WechatMiniprogram.Input) {
    this.setData({ community: String(event.detail.value) });
  },

  handleRoomFilterTap(event: WechatMiniprogram.TouchEvent) {
    const selectedRoom = String(event.currentTarget.dataset.value ?? "不限");
    this.setData({ selectedPlanKey: "", selectedRoom }, () => {
      this.applyFilters();
    });
  },

  handleAreaFilterTap(event: WechatMiniprogram.TouchEvent) {
    const selectedAreaRange = String(event.currentTarget.dataset.value ?? "不限");
    this.setData({ selectedAreaRange, selectedPlanKey: "" }, () => {
      this.applyFilters();
    });
  },

  applyFilters() {
    const plans = this.data.allPlans.filter(
      (plan) =>
        matchesRoom(plan, this.data.selectedRoom) &&
        matchesArea(plan, this.data.selectedAreaRange),
    );

    this.setData({ plans });
  },

  async handleSearch() {
    const city = toApiCity(this.data.city.trim());
    const community = this.data.community.trim();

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
      const plans = toPlanViews(await searchFloorplans({
        city,
        community,
      }));

      this.setData({
        allPlans: plans,
        selectedPlanKey: plans[0]?.plan_id ?? "",
      }, () => {
        this.applyFilters();
      });
    } catch (error) {
      this.setData({
        errorMessage: getErrorMessage(error, "户型搜索失败"),
        allPlans: [],
        plans: [],
        selectedPlanKey: "",
      });
    } finally {
      this.setData({ loading: false });
    }
  },

  handleSelectPlan(event: WechatMiniprogram.TouchEvent) {
    const selectedPlanKey = String(event.currentTarget.dataset.planKey ?? "");
    this.setData({ selectedPlanKey });
  },

  handleNext() {
    const plan = this.data.plans.find((item) => item.plan_id === this.data.selectedPlanKey);

    if (!plan) {
      this.setData({ errorMessage: "请选择一个户型" });
      return;
    }

    saveSelectedPlan(plan);
    wx.navigateTo({
      url: "/pages/floorplan-confirm/index",
    });
  },
});
