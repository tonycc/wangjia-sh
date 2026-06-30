import type {
  FloorPlanAreaCatalog,
  FloorPlanCommunitySearchResult,
  FloorPlanSearchResult,
} from "../../services/api";
import {
  getErrorMessage,
  listFloorplanAreas,
  saveSelectedPlan,
  searchFloorplanCommunities,
  searchFloorplans,
} from "../../services/api";
import { guardProtectedPage } from "../../services/session";

type FloorPlanView = FloorPlanSearchResult & {
  floorplanImage: string;
};

const FLOORPLAN_IMAGES = [
  "/assets/images/floorplan-a2.png",
  "/assets/images/floorplan-b1.png",
  "/assets/images/floorplan-c3.png",
];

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
    floorplanImage: plan.thumbnail_url || FLOORPLAN_IMAGES[index % FLOORPLAN_IMAGES.length],
  }));
}

Page({
  data: {
    provinces: [] as FloorPlanAreaCatalog["provinces"],
    provinceNames: [] as string[],
    selectedProvinceIndex: 0,
    cityNames: [] as string[],
    selectedCityIndex: 0,
    areaPickerRange: [[], []] as string[][],
    areaPickerValue: [0, 0] as number[],

    communityKeyword: "",
    communityOptions: [] as FloorPlanCommunitySearchResult[],
    selectedCommunity: null as FloorPlanCommunitySearchResult | null,
    communitySearchLoading: false,

    allPlans: [] as FloorPlanView[],
    plans: [] as FloorPlanView[],
    areaRanges: ["不限", "80-100", "100-120", "120+"],
    roomOptions: ["不限", "2室", "3室", "4室"],
    selectedRoom: "不限",
    selectedAreaRange: "不限",
    selectedPlanKey: "",

    loading: false,
    searched: false,
    errorMessage: "",
    areasLoading: true,
  },

  onLoad() {
    if (!guardProtectedPage({ requirePhoneBound: true })) {
      return;
    }

    void this.loadAreas();
  },

  async onPullDownRefresh() {
    if (!guardProtectedPage({ requirePhoneBound: true })) {
      wx.stopPullDownRefresh();
      return;
    }

    try {
      await this.loadAreas();
    } finally {
      wx.stopPullDownRefresh();
    }
  },

  async loadAreas() {
    try {
      const catalog = await listFloorplanAreas();
      const provinces = catalog.provinces ?? [];
      const provinceNames = provinces.map((p) => p.name);
      const cityNames = (provinces[0]?.cities ?? []).map((c) => c.name);
      this.setData({
        provinces,
        provinceNames,
        cityNames,
        selectedProvinceIndex: 0,
        selectedCityIndex: 0,
        areaPickerRange: [provinceNames, cityNames],
        areaPickerValue: [0, 0],
        areasLoading: false,
      });
    } catch {
      this.setData({
        errorMessage: "城市列表加载失败，请稍后重试",
        areasLoading: false,
      });
    }
  },

  getSelectedCity() {
    const provinces = this.data.provinces ?? [];
    const province = provinces[this.data.selectedProvinceIndex];
    const cities = province?.cities ?? [];
    return cities[this.data.selectedCityIndex] ?? null;
  },

  handleAreaColumnChange(event: WechatMiniprogram.PickerColumnChange) {
    const column = Number(event.detail.column);
    const value = Number(event.detail.value);
    const provinces = this.data.provinces ?? [];

    if (column === 0) {
      const cityNames = (provinces[value]?.cities ?? []).map((city) => city.name);
      this.setData({
        areaPickerRange: [this.data.provinceNames, cityNames],
        areaPickerValue: [value, 0],
      });
      return;
    }

    this.setData({
      areaPickerValue: [this.data.areaPickerValue[0] ?? 0, value],
    });
  },

  handleAreaChange(event: WechatMiniprogram.PickerChange) {
    const value = event.detail.value as number[];
    const provinceIndex = Number(value[0] ?? 0);
    const provinces = this.data.provinces ?? [];
    const cityNames = (provinces[provinceIndex]?.cities ?? []).map((city) => city.name);
    const cityIndex = Math.min(Number(value[1] ?? 0), Math.max(cityNames.length - 1, 0));
    const selectionChanged =
      provinceIndex !== this.data.selectedProvinceIndex ||
      cityIndex !== this.data.selectedCityIndex;

    if (!selectionChanged) {
      this.setData({
        areaPickerRange: [this.data.provinceNames, cityNames],
        areaPickerValue: [provinceIndex, cityIndex],
        cityNames,
      });
      return;
    }

    this.setData({
      selectedProvinceIndex: provinceIndex,
      selectedCityIndex: cityIndex,
      cityNames,
      areaPickerRange: [this.data.provinceNames, cityNames],
      areaPickerValue: [provinceIndex, cityIndex],
      communityKeyword: "",
      communityOptions: [],
      selectedCommunity: null,
      allPlans: [],
      plans: [],
      searched: false,
      selectedPlanKey: "",
      errorMessage: "",
    });
  },

  handleAreaCancel() {
    const provinceIndex = this.data.selectedProvinceIndex;
    const cityIndex = this.data.selectedCityIndex;
    const provinces = this.data.provinces ?? [];
    const cityNames = (provinces[provinceIndex]?.cities ?? []).map((city) => city.name);
    this.setData({
      cityNames,
      areaPickerRange: [this.data.provinceNames, cityNames],
      areaPickerValue: [provinceIndex, cityIndex],
    });
  },

  handleCommunityInput(event: WechatMiniprogram.Input) {
    this.setData({
      communityKeyword: String(event.detail.value),
      selectedCommunity: null,
    });
  },

  async handleCommunitySearch() {
    const keyword = this.data.communityKeyword.trim();
    if (keyword.length < 2) {
      this.setData({ errorMessage: "请输入至少 2 个字的小区名" });
      return;
    }

    const selectedCity = this.getSelectedCity();
    if (!selectedCity) {
      return;
    }

    this.setData({ communitySearchLoading: true, errorMessage: "" });
    try {
      const results = await searchFloorplanCommunities({
        area_id: selectedCity.id,
        keyword,
      });
      this.setData({
        communityOptions: results,
        communitySearchLoading: false,
      });
    } catch (error) {
      this.setData({
        errorMessage: getErrorMessage(error, "小区搜索失败"),
        communitySearchLoading: false,
      });
    }
  },

  async handleSelectCommunity(event: WechatMiniprogram.TouchEvent) {
    const index = Number(event.currentTarget.dataset.index);
    const community = this.data.communityOptions[index];
    if (!community) {
      return;
    }

    const selectedCity = this.getSelectedCity();
    if (!selectedCity) {
      return;
    }

    this.setData({
      selectedCommunity: community,
      communityOptions: [],
      communityKeyword: community.name,
      loading: true,
      searched: true,
      errorMessage: "",
    });

    try {
      const results = await searchFloorplans({
        area_id: selectedCity.id,
        community_id: community.community_id,
        community: community.name,
      });
      const plans = toPlanViews(results);
      this.setData(
        { allPlans: plans, selectedPlanKey: plans[0]?.plan_id ?? "" },
        () => {
          this.applyFilters();
        },
      );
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
