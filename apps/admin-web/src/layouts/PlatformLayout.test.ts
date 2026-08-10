import ElementPlus from "element-plus";
import { mount } from "@vue/test-utils";
import { describe, expect, it, vi } from "vitest";
import PlatformLayout from "./PlatformLayout.vue";

vi.mock("vue-router", () => ({
  RouterLink: {
    props: ["to"],
    template: "<a><slot /></a>",
  },
  RouterView: { template: "<main />" },
  useRoute: () => ({ path: "/platform/permissions" }),
  useRouter: () => ({ replace: vi.fn() }),
}));

vi.mock("../stores/auth", () => ({
  useAuthStore: () => ({ logout: vi.fn() }),
}));

vi.mock("../stores/identity", () => ({
  useIdentityStore: () => ({
    me: { display_name: "平台管理员" },
    hasPermission: (permission: string) => permission === "platform:user:manage",
  }),
}));

describe("PlatformLayout", () => {
  it("shows the permission catalog in platform navigation", () => {
    const wrapper = mount(PlatformLayout, {
      global: { plugins: [ElementPlus] },
    });

    expect(wrapper.text()).toContain("平台概览");
    expect(wrapper.text()).toContain("权限目录");
  });
});
