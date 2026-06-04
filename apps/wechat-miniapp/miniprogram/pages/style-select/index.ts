import type { FloorPlanSearchResult, QuotaSummary, StyleTemplate } from "../../services/api";
import {
  getErrorMessage,
  getSelectedPlan,
  getTodayQuota,
  listStyleTemplates,
  saveSelectedStyleTemplate,
} from "../../services/api";
import { guardProtectedPage } from "../../services/session";

type StyleView = StyleTemplate & {
  badge: string;
  displayDescription: string;
  displayName: string;
  imageUrl: string;
};

const STYLE_PRESENTATION: Record<string, Omit<StyleView, keyof StyleTemplate>> = {
  light_luxury: {
    badge: "",
    displayDescription: "精致硬装，细节考究，演绎都市生活格调。",
    displayName: "都会精装",
    imageUrl: "/assets/images/interior-urban.jpg",
  },
  modern_minimal: {
    badge: "推荐",
    displayDescription: "简约利落，质感克制，适合追求品质感的家。",
    displayName: "现代雅致",
    imageUrl: "/assets/images/interior-modern.jpg",
  },
  warm_wood: {
    badge: "",
    displayDescription: "原木与暖色基调，舒适治愈，回归自然。",
    displayName: "温润自然",
    imageUrl: "/assets/images/interior-natural.jpg",
  },
};

function toStyleView(style: StyleTemplate): StyleView {
  const presentation = STYLE_PRESENTATION[style.code] ?? {
    badge: "",
    displayDescription: style.description,
    displayName: style.name,
    imageUrl: "/assets/images/interior-modern.jpg",
  };

  return {
    ...style,
    ...presentation,
  };
}

Page({
  data: {
    errorMessage: "",
    loading: false,
    plan: null as FloorPlanSearchResult | null,
    quota: null as QuotaSummary | null,
    selectedStyleId: "",
    styles: [] as StyleView[],
  },

  async onLoad() {
    if (!guardProtectedPage({ requirePhoneBound: true })) {
      return;
    }

    await this.loadStyleData();
  },

  async onPullDownRefresh() {
    if (!guardProtectedPage({ requirePhoneBound: true })) {
      wx.stopPullDownRefresh();
      return;
    }

    try {
      await this.loadStyleData();
    } finally {
      wx.stopPullDownRefresh();
    }
  },

  async loadStyleData() {
    const plan = getSelectedPlan();

    if (!plan) {
      this.setData({ errorMessage: "请先选择户型" });
      return;
    }

    this.setData({
      errorMessage: "",
      loading: true,
      plan,
    });

    try {
      const [styles, quota] = await Promise.all([listStyleTemplates(), getTodayQuota()]);
      const enabledStyles = styles.filter((style) => style.enabled).map(toStyleView);

      this.setData({
        quota,
        selectedStyleId: enabledStyles[0]?.id ?? "",
        styles: enabledStyles,
      });
    } catch (error) {
      this.setData({
        errorMessage: getErrorMessage(error, "风格模板加载失败"),
      });
    } finally {
      this.setData({ loading: false });
    }
  },

  handleSelectStyle(event: WechatMiniprogram.TouchEvent) {
    this.setData({
      selectedStyleId: String(event.currentTarget.dataset.styleId ?? ""),
    });
  },

  handleConfirmStyle() {
    const plan = this.data.plan;
    const styleTemplateId = this.data.selectedStyleId;

    if (!plan || !styleTemplateId) {
      this.setData({ errorMessage: "请选择户型和风格" });
      return;
    }

    const selectedStyle = this.data.styles.find((style) => style.id === styleTemplateId);

    if (!selectedStyle) {
      this.setData({ errorMessage: "请选择装修风格" });
      return;
    }

    saveSelectedStyleTemplate(selectedStyle);
    wx.navigateTo({ url: "/pages/layout-confirm/index" });
  },
});
