import {
  getErrorMessage,
  getLatestRenderJob,
  getSelectedPlan,
  submitConsultLead,
} from "../../services/api";
import { getSession, guardProtectedPage } from "../../services/session";

Page({
  data: {
    city: "上海",
    contactName: "王先生",
    errorMessage: "",
    jobId: "",
    note: "",
    phone: "",
    submitting: false,
  },

  onLoad(options: Record<string, string | undefined>) {
    if (!guardProtectedPage({ requirePhoneBound: true })) {
      return;
    }

    const latestJob = getLatestRenderJob();
    const selectedPlan = getSelectedPlan();
    const session = getSession();
    const jobId = options.jobId ? decodeURIComponent(options.jobId) : latestJob?.id ?? "";
    const city = latestJob?.floor_plan_snapshot?.city ?? selectedPlan?.city ?? this.data.city;

    this.setData({
      city,
      jobId,
      phone: session?.phone ?? "",
    });

    if (!jobId) {
      this.setData({ errorMessage: "暂时无法找到渲染任务" });
    }
  },

  handleContactNameInput(event: WechatMiniprogram.Input) {
    this.setData({ contactName: String(event.detail.value) });
  },

  handlePhoneInput(event: WechatMiniprogram.Input) {
    this.setData({ phone: String(event.detail.value) });
  },

  handleCityInput(event: WechatMiniprogram.Input) {
    this.setData({ city: String(event.detail.value) });
  },

  handleNoteInput(event: WechatMiniprogram.Input) {
    this.setData({ note: String(event.detail.value) });
  },

  async handleSubmit() {
    const jobId = this.data.jobId;
    const contactName = this.data.contactName.trim();
    const phone = this.data.phone.trim();
    const city = this.data.city.trim();
    const note = this.data.note.trim();

    if (!jobId) {
      this.setData({ errorMessage: "暂时无法找到渲染任务" });
      return;
    }

    if (!contactName) {
      this.setData({ errorMessage: "请输入联系人" });
      return;
    }

    if (!/^1\d{10}$/.test(phone)) {
      this.setData({ errorMessage: "请输入 11 位手机号" });
      return;
    }

    if (!city) {
      this.setData({ errorMessage: "请输入城市" });
      return;
    }

    this.setData({
      errorMessage: "",
      submitting: true,
    });

    try {
      const lead = await submitConsultLead(jobId, {
        city,
        contact_name: contactName,
        note: note || undefined,
        phone,
      });

      wx.redirectTo({
        url: `/pages/lead-success/index?jobId=${encodeURIComponent(jobId)}&duplicated=${
          lead.duplicated ? "1" : "0"
        }`,
      });
    } catch (error) {
      this.setData({
        errorMessage: getErrorMessage(error, "咨询线索提交失败"),
      });
    } finally {
      this.setData({ submitting: false });
    }
  },

});
