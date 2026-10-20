import ElementPlus from "element-plus";
import { mount } from "@vue/test-utils";
import { describe, expect, it, vi } from "vitest";
import SupplyLayout from "./SupplyLayout.vue";

vi.mock("vue-router", () => ({
  RouterLink: {
    props: ["to"],
    template: "<a><slot /></a>",
  },
  RouterView: {
    template: "<main />",
  },
  useRoute: () => ({ path: "/supply/materials/products", meta: {} }),
  useRouter: () => ({ push: vi.fn(), replace: vi.fn() }),
}));

vi.mock("../stores/auth", () => ({
  useAuthStore: () => ({ logout: vi.fn() }),
}));

vi.mock("../stores/identity", () => ({
  useIdentityStore: () => ({
    me: { display_name: "测试用户" },
    tenant: { name: "测试租户" },
    hasPermission: () => true,
    hasModule: () => true,
  }),
}));

describe("SupplyLayout", () => {
  it("uses material center as the material module group name", () => {
    const wrapper = mount(SupplyLayout, { global: { plugins: [ElementPlus] } });

    expect(wrapper.text()).toContain("物料中心");
    expect(wrapper.text()).toContain("户型布局");
    expect(wrapper.text()).not.toContain("材料管理");
  });

  it("uses user terminology for tenant identity management", () => {
    const wrapper = mount(SupplyLayout, { global: { plugins: [ElementPlus] } });

    expect(wrapper.text()).toContain("用户管理");
    expect(wrapper.text()).toContain("用户会话");
    expect(wrapper.text()).toContain("权限目录");
    expect(wrapper.text()).not.toContain("成员管理");
  });
});
