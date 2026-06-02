import type { FloorPlanSearchResult, QuotaSummary, StyleTemplate } from "../../services/api";
import {
  createIdempotencyKey,
  createRenderJob,
  getErrorMessage,
  getSelectedPlan,
  getSelectedRoomNameOverrides,
  getTodayQuota,
  listStyleTemplates,
  saveLatestRenderJob,
} from "../../services/api";
import { guardProtectedPage } from "../../services/session";
import { requestRenderDoneSubscription } from "../../services/subscribe-message";

type StyleView = StyleTemplate & {
  badge: string;
  displayDescription: string;
  displayName: string;
  imageUrl: string;
};

interface CreationStep {
  detail: string;
  label: string;
}

let creationFeedbackTimer: number | null = null;

const CREATION_STEPS: CreationStep[] = [
  {
    detail: "正在读取户型结构和空间命名",
    label: "整理户型",
  },
  {
    detail: "正在同步你选择的装修风格",
    label: "锁定风格",
  },
  {
    detail: "正在提交生成任务，不用反复点击",
    label: "进入队列",
  },
  {
    detail: "创建完成后会自动进入生成进度",
    label: "准备跳转",
  },
];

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

function stopCreationFeedback(): void {
  if (creationFeedbackTimer !== null) {
    clearInterval(creationFeedbackTimer);
    creationFeedbackTimer = null;
  }
}

function getCreationStepIndex(elapsedSeconds: number): number {
  return Math.min(CREATION_STEPS.length - 1, Math.floor(elapsedSeconds / 4));
}

function getCreationProgressPercent(elapsedSeconds: number): number {
  return Math.min(92, 18 + elapsedSeconds * 6);
}

Page({
  data: {
    createJobIdempotencyKey: "",
    creationElapsedSeconds: 0,
    creationProgressPercent: 18,
    creationStepDetail: CREATION_STEPS[0].detail,
    creationStepIndex: 0,
    creationSteps: CREATION_STEPS,
    creating: false,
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

    if (this.data.creating) {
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

  onUnload() {
    stopCreationFeedback();
  },

  handleSelectStyle(event: WechatMiniprogram.TouchEvent) {
    this.setData({
      createJobIdempotencyKey: "",
      selectedStyleId: String(event.currentTarget.dataset.styleId ?? ""),
    });
  },

  startCreationFeedback() {
    stopCreationFeedback();
    this.setData({
      creationElapsedSeconds: 0,
      creationProgressPercent: getCreationProgressPercent(0),
      creationStepDetail: CREATION_STEPS[0].detail,
      creationStepIndex: 0,
    });

    creationFeedbackTimer = setInterval(() => {
      const nextElapsedSeconds = this.data.creationElapsedSeconds + 1;
      const nextStepIndex = getCreationStepIndex(nextElapsedSeconds);

      this.setData({
        creationElapsedSeconds: nextElapsedSeconds,
        creationProgressPercent: getCreationProgressPercent(nextElapsedSeconds),
        creationStepDetail: CREATION_STEPS[nextStepIndex].detail,
        creationStepIndex: nextStepIndex,
      });
    }, 1000);
  },

  async handleCreateJob() {
    const plan = this.data.plan;
    const styleTemplateId = this.data.selectedStyleId;

    if (!plan || !styleTemplateId) {
      this.setData({ errorMessage: "请选择户型和风格" });
      return;
    }

    const idempotencyKey =
      this.data.createJobIdempotencyKey || createIdempotencyKey("miniapp-create-render-job");

    this.setData({
      createJobIdempotencyKey: idempotencyKey,
      creating: true,
      errorMessage: "",
    });
    this.startCreationFeedback();

    try {
      const job = await createRenderJob(
        {
          plan_id: plan.plan_id,
          room_name_overrides: getSelectedRoomNameOverrides(),
          style_template_id: styleTemplateId,
        },
        { idempotencyKey },
      );

      saveLatestRenderJob(job);
      this.setData({ createJobIdempotencyKey: "" });
      await requestRenderDoneSubscription();
      wx.navigateTo({
        url: `/pages/render-wait/index?jobId=${encodeURIComponent(job.id)}`,
      });
    } catch (error) {
      stopCreationFeedback();
      this.setData({
        errorMessage: getErrorMessage(error, "渲染任务创建失败"),
      });
    } finally {
      stopCreationFeedback();
      this.setData({ creating: false });
    }
  },
});
