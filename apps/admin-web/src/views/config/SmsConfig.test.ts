import { flushPromises, mount } from "@vue/test-utils";
import { createPinia, setActivePinia } from "pinia";
import { beforeEach, describe, expect, it, vi } from "vitest";
import ElementPlus, { ElMessage, ElMessageBox } from "element-plus";

import SmsConfig from "./SmsConfig.vue";
import { useIdentityStore } from "../../stores/identity";
import * as client from "../../api/client";

vi.mock("../../api/client", async () => {
  const actual = await vi.importActual<typeof import("../../api/client")>("../../api/client");
  return {
    ...actual,
    getAdminSmsConfig: vi.fn(),
    updateAdminSmsConfig: vi.fn(),
    resetAdminConfigFields: vi.fn(),
  };
});

const sampleConfig: client.AdminSmsConfig = {
  plan_web_enabled: true,
  plan_web_sms_daily_limit: 3000,
  plan_web_sms_region: "ap-guangzhou",
  plan_web_sms_sdk_app_id: "1400123456",
  plan_web_sms_sign_name: "测试签名",
  plan_web_sms_template_id: "998877",
  plan_web_captcha_app_id: 2001234567,
  tencent_secret_id_configured: true,
  tencent_secret_id_masked: "AKID****1234",
  tencent_secret_key_configured: false,
  tencent_secret_key_masked: "",
  captcha_app_secret_key_configured: true,
  captcha_app_secret_key_masked: "CAPT****9012",
  customized_fields: ["plan_web_enabled", "plan_web_sms_sdk_app_id"],
};

describe("SmsConfig", () => {
  beforeEach(() => {
    setActivePinia(createPinia());
    vi.clearAllMocks();
    vi.mocked(client.getAdminSmsConfig).mockResolvedValue(sampleConfig);
    vi.mocked(client.updateAdminSmsConfig).mockResolvedValue(sampleConfig);
    vi.mocked(client.resetAdminConfigFields).mockResolvedValue({ ok: true });
    vi.spyOn(ElMessageBox, "confirm").mockResolvedValue("confirm" as never);
    vi.spyOn(ElMessage, "success").mockImplementation(() => undefined as never);
    vi.spyOn(ElMessage, "warning").mockImplementation(() => undefined as never);
    vi.spyOn(ElMessage, "error").mockImplementation(() => undefined as never);
  });

  function setPermissions(permissions: string[]) {
    const identity = useIdentityStore();
    identity.me = {
      identity_user_id: "u1",
      subject_scope: "tenant",
      client_id: "admin-web",
      roles: [],
      permissions,
      modules_enabled: ["ops"],
      tenant: { id: "system_default", code: "system_default", name: "默认租户", status: "active" },
    } as never;
  }

  it("loads config and submits updated fields after confirmation", async () => {
    setPermissions(["admin:config:write"]);
    const wrapper = mount(SmsConfig, { global: { plugins: [ElementPlus] } });
    await flushPromises();

    expect(wrapper.text()).toContain("SecretId：已配置");
    expect(wrapper.text()).toContain("SecretKey：未配置");

    const saveBtn = wrapper.findAll("button").find((b) => b.text().trim() === "保存配置");
    expect(saveBtn).toBeTruthy();
    await saveBtn!.trigger("click");
    await flushPromises();

    expect(ElMessageBox.confirm).toHaveBeenCalledTimes(1);
    expect(client.updateAdminSmsConfig).toHaveBeenCalledWith({
      plan_web_enabled: true,
      plan_web_sms_daily_limit: 3000,
      plan_web_sms_region: "ap-guangzhou",
      plan_web_sms_sdk_app_id: "1400123456",
      plan_web_sms_sign_name: "测试签名",
      plan_web_sms_template_id: "998877",
      plan_web_captcha_app_id: 2001234567,
    });
    wrapper.unmount();
  });

  it("hides write actions when user lacks admin:config:write permission", async () => {
    setPermissions(["admin:read"]);
    const wrapper = mount(SmsConfig, { global: { plugins: [ElementPlus] } });
    await flushPromises();

    expect(wrapper.findAll("button").some((b) => b.text().trim() === "保存配置")).toBe(false);
    expect(wrapper.findAll("button").some((b) => b.text().trim() === "清除")).toBe(false);
    wrapper.unmount();
  });
});
