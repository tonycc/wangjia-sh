import { useQuantityStore } from "../../stores/quantity";
// 样例仅作为组件测试夹具，运行时仓库始终调用真实 API。
vi.mock("../../quantity/quantityRepository", async () => {
  const { createMockQuantityRepository } = await import("../../quantity/mockQuantityRepository");
  return { quantityRepository: createMockQuantityRepository() };
});
import { createPinia, setActivePinia } from "pinia";
import { flushPromises, shallowMount } from "@vue/test-utils";
import { beforeEach, describe, expect, it, vi } from "vitest";
import QuantityDetail from "./QuantityDetail.vue";
import ExportDialog from "./ExportDialog.vue";
import PartTable from "./PartTable.vue";
import VersionCompare from "./VersionCompare.vue";

const push = vi.fn();
const replace = vi.fn();
const currentRoute = { value: { query: {} as Record<string, string> } };
vi.mock("vue-router", () => ({ useRouter: () => ({ push, replace, currentRoute }) }));

describe("QuantityDetail", () => {
  beforeEach(() => {
    setActivePinia(createPinia());
    push.mockReset();
    replace.mockReset();
    currentRoute.value.query = {};
  });

  it("is a read-only quantity review page", async () => {
    const wrapper = shallowMount(QuantityDetail, { props: { sheetId: "quantity-sheet-001" } });
    await flushPromises();

    expect(wrapper.text()).toContain("云栖样板间");
    expect(wrapper.findComponent(PartTable).exists()).toBe(false);
    expect(wrapper.findComponent(ExportDialog).exists()).toBe(false);
    expect(wrapper.findComponent(VersionCompare).exists()).toBe(false);
    expect(wrapper.text()).not.toContain("查看差异");
  });

  it("shows quantity details grouped by component in the workspace table style", async () => {
    const wrapper = shallowMount(QuantityDetail, { props: { sheetId: "quantity-sheet-001" } });
    await flushPromises();

    expect(wrapper.find(".quantity-component-table").exists()).toBe(true);
    expect(wrapper.text()).toContain("按组件查看");
    expect(wrapper.text()).toContain("名称 / 材质");
    expect(wrapper.text()).toContain("产品信息");
    expect(wrapper.text()).toContain("算量标签");
    expect(wrapper.text()).toContain("面积 (㎡)");
    expect(wrapper.text()).toContain("件数");
    expect(wrapper.findAll("tr.component-row")[0].text()).toContain("客厅");
    expect(wrapper.findAll("tr.component-row")[0].text()).not.toContain("component-living");
    expect(wrapper.text()).toContain("客厅墙面漆");
    expect(wrapper.text()).toContain("乳胶漆-暖白");
    expect(wrapper.text()).toContain("橡木餐桌");
  });

  it("renders API m2 quantities in the area column, not the count column", async () => {
    const wrapper = shallowMount(QuantityDetail, { props: { sheetId: "quantity-sheet-001" } });
    await flushPromises();
    const store = useQuantityStore();
    store.currentSheet!.parts = [{ ...store.currentSheet!.parts[0], unit: "m2", quantity: "2.50" }];
    await flushPromises();
    const cells = wrapper.find("tr.part-row").findAll("td");
    expect(cells[4].text()).toBe("2.50");
    expect(cells[7].text()).toBe("-");
    expect(wrapper.find("tr.component-row").findAll("td")[4].text()).toBe("2.50");
    wrapper.unmount();
  });

  it("renders operation version tabs and switches detail on tab click", async () => {
    const wrapper = shallowMount(QuantityDetail, { props: { sheetId: "quantity-sheet-001" } });
    await flushPromises();

    const tabs = wrapper.findAll('[data-action^="version-tab:"]');
    expect(tabs.length).toBe(2);
    // 默认选中第一个运营版本 operation-v2（草稿）
    const activeTab = wrapper.find(".version-tab.active");
    expect(activeTab.exists()).toBe(true);
    expect(activeTab.text()).toContain("运营 V2");
    expect(activeTab.text()).toContain("草稿");
    expect(replace).not.toHaveBeenCalled();

    // 切换到 operation-v1（已发布）
    await wrapper.get('[data-action="version-tab:operation-v1"]').trigger("click");
    expect(replace).toHaveBeenCalledWith({
      query: expect.objectContaining({ operationVersionId: "operation-v1" }),
    });
  });

  it("reloads detail content when the active operation version changes", async () => {
    const wrapper = shallowMount(QuantityDetail, { props: { sheetId: "quantity-sheet-001" } });
    await flushPromises();
    // 默认加载 operation-v2：客厅地砖面积 30.00
    expect(wrapper.text()).toContain("30.00");
    expect(wrapper.text()).not.toContain("32.50");

    // 路由 query 变化后 prop 更新，触发重新加载 operation-v1
    await wrapper.setProps({ sheetId: "quantity-sheet-001", operationVersionId: "operation-v1" });
    await flushPromises();
    expect(wrapper.text()).toContain("32.50");
  });
});
