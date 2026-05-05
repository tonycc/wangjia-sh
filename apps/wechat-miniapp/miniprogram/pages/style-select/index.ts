import type { FloorPlanSearchResult, QuotaSummary, StyleTemplate } from "../../services/api";
import {
  createRenderJob,
  getErrorMessage,
  getSelectedPlan,
  getTodayQuota,
  listStyleTemplates,
  saveLatestRenderJob,
} from "../../services/api";

Page({
  data: {
    creating: false,
    errorMessage: "",
    loading: false,
    plan: null as FloorPlanSearchResult | null,
    quota: null as QuotaSummary | null,
    selectedStyleId: "",
    styles: [] as StyleTemplate[],
  },

  async onLoad() {
    const plan = getSelectedPlan();

    if (!plan) {
      this.setData({ errorMessage: "请先选择户型" });
      return;
    }

    this.setData({
      loading: true,
      plan,
    });

    try {
      const [styles, quota] = await Promise.all([listStyleTemplates(), getTodayQuota()]);
      const enabledStyles = styles.filter((style) => style.enabled);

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

  async handleCreateJob() {
    const plan = this.data.plan;
    const styleTemplateId = this.data.selectedStyleId;

    if (!plan || !styleTemplateId) {
      this.setData({ errorMessage: "请选择户型和风格" });
      return;
    }

    this.setData({
      creating: true,
      errorMessage: "",
    });

    try {
      const job = await createRenderJob({
        plan_id: plan.plan_id,
        style_template_id: styleTemplateId,
      });

      saveLatestRenderJob(job);
      wx.navigateTo({
        url: `/pages/render-wait/index?jobId=${encodeURIComponent(job.id)}`,
      });
    } catch (error) {
      this.setData({
        errorMessage: getErrorMessage(error, "渲染任务创建失败"),
      });
    } finally {
      this.setData({ creating: false });
    }
  },
});
