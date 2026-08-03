import type {
  FloorPlanAreaCatalog,
  FloorPlanCommunitySearchResult,
  FloorPlanSearchResult,
} from "../../services/api";
import {
  getErrorMessage,
  getSelectedPlanHistory,
  listFloorplanAreas,
  saveSelectedPlan,
  searchFloorplanCommunities,
  searchFloorplans,
} from "../../services/api";
import { findNearestCatalogCity } from "../../lib/location/city-location";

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

function getFuzzyLocation(): Promise<{ latitude: number; longitude: number }> {
  return new Promise((resolve, reject) => {
    if (typeof wx.getFuzzyLocation !== "function") {
      reject(new Error("当前微信版本不支持模糊定位"));
      return;
    }
    wx.getFuzzyLocation({
      type: "gcj02",
      success: ({ latitude, longitude }) => resolve({ latitude, longitude }),
      fail: reject,
    });
  });
}

function getLocationErrorMessage(error: unknown): string {
  if (typeof error === "object" && error !== null && "errMsg" in error) {
    return String(error.errMsg);
  }
  return error instanceof Error ? error.message : String(error);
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
    historyPlans: [] as FloorPlanView[],
    displayPlans: [] as FloorPlanView[],
    areaRanges: ["不限", "80-100", "100-120", "120+"],
    roomOptions: ["不限", "2室", "3室", "4室"],
    selectedRoom: "不限",
    selectedAreaRange: "不限",
    selectedPlanKey: "",

    loading: false,
    searched: false,
    errorMessage: "",
    areasLoading: true,
    locating: false,
    locationStatus: "",
  },

  hasAttemptedAutoLocation: false,

  onLoad() {
    const historyPlans = toPlanViews(getSelectedPlanHistory());
    this.setData({
      historyPlans,
      displayPlans: historyPlans,
      selectedPlanKey: historyPlans[0]?.plan_id ?? "",
    });
    void this.loadAreas();
  },

  async onPullDownRefresh() {
    try {
      await this.loadAreas();
    } finally {
      wx.stopPullDownRefresh();
    }
  },

  async loadAreas() {
    this.setData({ areasLoading: true });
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
      if (!this.hasAttemptedAutoLocation) {
        this.hasAttemptedAutoLocation = true;
        await this.locateCurrentCity(false);
      }
    } catch {
      this.setData({
        errorMessage: "城市列表加载失败，请稍后重试",
        areasLoading: false,
      });
    }
  },

  async locateCurrentCity(manual: boolean) {
    const provinces = this.data.provinces ?? [];
    if (this.data.locating || this.data.areasLoading || provinces.length === 0) {
      return;
    }

    this.setData({ locating: true, locationStatus: "正在定位当前城市…" });
    try {
      const location = await getFuzzyLocation();
      const match = findNearestCatalogCity(
        provinces,
        location.latitude,
        location.longitude,
      );
      if (!match) {
        this.setData({ locationStatus: "暂未匹配到可用城市，请手动选择" });
        if (manual) {
          wx.showToast({ title: "暂未匹配到可用城市", icon: "none" });
        }
        return;
      }

      const cityNames = (
        provinces[match.provinceIndex]?.cities ?? []
      ).map((city) => city.name);
      const selectionChanged =
        match.provinceIndex !== this.data.selectedProvinceIndex ||
        match.cityIndex !== this.data.selectedCityIndex;
      this.setData({
        selectedProvinceIndex: match.provinceIndex,
        selectedCityIndex: match.cityIndex,
        cityNames,
        areaPickerRange: [this.data.provinceNames, cityNames],
        areaPickerValue: [match.provinceIndex, match.cityIndex],
        locationStatus: `已定位到 ${match.cityName}`,
        ...(selectionChanged
          ? {
              communityKeyword: "",
              communityOptions: [],
              selectedCommunity: null,
              allPlans: [],
              plans: [],
              displayPlans: this.data.historyPlans,
              searched: false,
              selectedPlanKey: this.data.historyPlans[0]?.plan_id ?? "",
              errorMessage: "",
            }
          : {}),
      });
      if (manual) {
        wx.showToast({ title: `已定位到 ${match.cityName}`, icon: "none" });
      }
    } catch (error) {
      const message = getLocationErrorMessage(error);
      const denied = /auth deny|authorize|permission/i.test(message);
      this.setData({
        locationStatus: denied
          ? "定位权限未开启，仍可手动选择城市"
          : "定位失败，仍可手动选择城市",
      });
      if (manual && denied) {
        wx.showModal({
          title: "开启定位权限",
          content: "仅使用模糊位置在本地匹配城市，不会上传或保存您的经纬度。",
          cancelText: "暂不开启",
          confirmText: "去设置",
          success: (result) => {
            if (result.confirm) {
              wx.openSetting();
            }
          },
        });
      } else if (manual) {
        wx.showToast({ title: "定位失败，请手动选择城市", icon: "none" });
      }
    } finally {
      this.setData({ locating: false });
    }
  },

  handleLocateCurrentCity() {
    void this.locateCurrentCity(true);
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
      displayPlans: this.data.historyPlans,
      searched: false,
      selectedPlanKey: this.data.historyPlans[0]?.plan_id ?? "",
      errorMessage: "",
      locationStatus: "",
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
      displayPlans: [],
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
        { allPlans: plans, displayPlans: plans, selectedPlanKey: plans[0]?.plan_id ?? "" },
        () => {
          this.applyFilters();
        },
      );
    } catch (error) {
      this.setData({
        errorMessage: getErrorMessage(error, "户型搜索失败"),
        allPlans: [],
        plans: [],
        displayPlans: [],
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

    this.setData({ plans, displayPlans: plans });
  },

  handleSelectPlan(event: WechatMiniprogram.TouchEvent) {
    const selectedPlanKey = String(event.currentTarget.dataset.planKey ?? "");
    this.setData({ selectedPlanKey });
  },

  handleNext() {
    const plan = this.data.displayPlans.find((item) => item.plan_id === this.data.selectedPlanKey);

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
