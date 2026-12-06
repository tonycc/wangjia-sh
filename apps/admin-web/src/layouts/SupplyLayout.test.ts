import ElementPlus from "element-plus";
import { flushPromises, mount } from "@vue/test-utils";
import { createPinia, setActivePinia } from "pinia";
import { beforeEach, describe, expect, it, vi } from "vitest";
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

const { identityState } = vi.hoisted(() => ({
  identityState: {
    me: {
      display_name: "测试用户",
      organization_name: "上海分公司" as string | null,
    },
    tenant: { name: "测试租户" },
    tenantId: null as string | null,
    hasPermission: () => true,
    hasModule: () => true,
  },
}));

const listWorkflowTasks = vi.hoisted(() => vi.fn());
const navigationApi = vi.hoisted(() => ({
  getNavigation: vi.fn(),
  updateNavigation: vi.fn(),
}));
vi.mock("../api/workflow", () => ({ listWorkflowTasks }));
vi.mock("../api/navigation", () => navigationApi);

vi.mock("../stores/identity", () => ({
  useIdentityStore: () => identityState,
}));

describe("SupplyLayout", () => {
  beforeEach(() => {
    setActivePinia(createPinia());
    navigationApi.getNavigation.mockReset();
    navigationApi.getNavigation.mockResolvedValue({ entries: [], group_order: [] });
  });

  it("shows the current user's company in the header", async () => {
    identityState.me.organization_name = "上海分公司";
    const assigned = mount(SupplyLayout, { global: { plugins: [ElementPlus, createPinia()] } });
    expect(assigned.get(".header-company").text()).toBe("上海分公司");
    await assigned.get(".header-user-btn").trigger("click");
    expect(assigned.get(".dropdown-tenant").text()).toBe("上海分公司");

    identityState.me.organization_name = null;
    const unassigned = mount(SupplyLayout, { global: { plugins: [ElementPlus, createPinia()] } });
    expect(unassigned.find(".header-company").exists()).toBe(false);
    identityState.me.organization_name = "上海分公司";
  });

  it("uses material center as the material module group name", () => {
    const wrapper = mount(SupplyLayout, { global: { plugins: [ElementPlus, createPinia()] } });

    expect(wrapper.text()).toContain("物料中心");
    expect(wrapper.text()).toContain("户型布局");
    expect(wrapper.text()).not.toContain("材料管理");
  });

  it("keeps brand party management outside the material center group", () => {
    const wrapper = mount(SupplyLayout, { global: { plugins: [ElementPlus, createPinia()] } });
    const groups = wrapper.findAll(".nav-group");
    const labelOf = (group: (typeof groups)[number]) => {
      const label = group.find(".nav-group-label");
      return label.exists() ? label.text() : "";
    };
    const brandParty = groups.find((group) => labelOf(group).includes("供应商管理"));
    const material = groups.find((group) => labelOf(group).includes("物料中心"));

    expect(brandParty?.text()).toContain("产品供应商");
    expect(brandParty?.text()).toContain("设计供应商");
    expect(brandParty?.text()).not.toContain("供应商列表");
    expect(material?.text()).not.toContain("供应商");
  });

  it("uses user terminology for tenant identity management", () => {
    const wrapper = mount(SupplyLayout, { global: { plugins: [ElementPlus, createPinia()] } });

    expect(wrapper.text()).toContain("用户管理");
    expect(wrapper.text()).toContain("用户会话");
    expect(wrapper.text()).toContain("权限目录");
    expect(wrapper.text()).toContain("客服工单");
    expect(wrapper.text()).not.toContain("成员管理");
  });

  it("shows support tickets as its own module", () => {
    const wrapper = mount(SupplyLayout, { global: { plugins: [ElementPlus, createPinia()] } });
    const groups = wrapper.findAll(".nav-group");
    const labelOf = (group: (typeof groups)[number]) => {
      const label = group.find(".nav-group-label");
      return label.exists() ? label.text() : "";
    };
    const business = groups.find((group) => labelOf(group).includes("业务管理"));
    const support = groups.find((group) => labelOf(group).includes("客服工单"));

    expect(business?.text()).not.toContain("客服工单");
    expect(business?.text()).not.toContain("工单列表");
    expect(support?.text()).toContain("工单列表");
  });

  it("shows workflow entries and the pending review badge", async () => {
    listWorkflowTasks.mockResolvedValue({
      items: [],
      total: 0,
      page: 1,
      page_size: 1,
      tab_counts: { pending: 5, handled: 0, all: 5 },
    });
    identityState.tenantId = "tenant-1";
    const wrapper = mount(SupplyLayout, { global: { plugins: [ElementPlus, createPinia()] } });
    await flushPromises();

    const groups = wrapper.findAll(".nav-group");
    const labelOf = (group: (typeof groups)[number]) => {
      const label = group.find(".nav-group-label");
      return label.exists() ? label.text() : "";
    };
    const review = groups.find((group) => labelOf(group).includes("审核中心"));
    const material = groups.find((group) => labelOf(group).includes("物料中心"));

    expect(review?.text()).toContain("产品审核");
    expect(review?.get('[data-field="nav-badge"]').text()).toBe("5");
    expect(material?.text()).not.toContain("产品审核");
    expect(wrapper.text()).toContain("审批配置");
    expect(wrapper.text()).toContain("菜单管理");
    expect(wrapper.text()).not.toContain("菜单名称");
    expect(wrapper.findAll(".nav-group-label").map((node) => node.text().trim())).toEqual([
      "概览",
      "业务管理",
      "项目管理",
      "供应商管理",
      "物料中心",
      "审核中心",
      "客服工单",
      "系统设置",
    ]);
    expect(listWorkflowTasks).toHaveBeenCalledWith({ tab: "pending", page: 1, page_size: 1 });
    identityState.tenantId = null;
  });

  it("reorders top-level menu groups by navigation group_order and toggles by group key", async () => {
    navigationApi.getNavigation.mockResolvedValue({
      entries: [
        { key: "group:material", kind: "group", parent_key: null, default_label: "物料中心", label: "商品库" },
        { key: "group:overview", kind: "group", parent_key: null, default_label: "概览", label: "概览" },
      ],
      group_order: ["group:material", "group:project", "group:overview"],
    });
    identityState.tenantId = "tenant-order";
    const wrapper = mount(SupplyLayout, { global: { plugins: [ElementPlus, createPinia()] } });
    await flushPromises();

    const labels = wrapper.findAll(".nav-group-label").map((node) => node.text().trim());
    expect(labels.slice(0, 3)).toEqual(["商品库", "项目管理", "概览"]);

    // 点击重排后的第一个分组（商品库）应折叠该分组，而非原索引 0（概览）
    await wrapper.findAll(".nav-group-label")[0].trigger("click");
    const firstGroup = wrapper.findAll(".nav-group")[0];
    const thirdGroup = wrapper.findAll(".nav-group")[2];
    expect(firstGroup.text()).not.toContain("产品管理");
    expect(thirdGroup.text()).toContain("概览");
    identityState.tenantId = null;
  });
});
