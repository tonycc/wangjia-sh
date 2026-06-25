import { createPinia, setActivePinia } from "pinia";
import { flushPromises, shallowMount } from "@vue/test-utils";
import { beforeEach, describe, expect, it, vi } from "vitest";
import QuantityDetail from "./QuantityDetail.vue";
import ExportDialog from "./ExportDialog.vue";
import PartTable from "./PartTable.vue";
import SkuMappingDialog from "./SkuMappingDialog.vue";
import SyncFailurePanel from "./SyncFailurePanel.vue";
import VersionCompare from "./VersionCompare.vue";

const push = vi.fn();
vi.mock("vue-router", () => ({ useRouter: () => ({ push }) }));

describe("QuantityDetail", () => {
  beforeEach(() => {
    setActivePinia(createPinia());
    push.mockReset();
  });

  it("is a read-only quantity review page", async () => {
    const wrapper = shallowMount(QuantityDetail, { props: { sheetId: "quantity-sheet-001" } });
    await flushPromises();

    expect(wrapper.text()).toContain("云栖样板间");
    expect(wrapper.findComponent(PartTable).exists()).toBe(false);
    expect(wrapper.findComponent(SkuMappingDialog).exists()).toBe(false);
    expect(wrapper.findComponent(ExportDialog).exists()).toBe(false);
    expect(wrapper.findComponent(SyncFailurePanel).exists()).toBe(false);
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
    expect(wrapper.text()).toContain("组件 component-living");
    expect(wrapper.text()).toContain("客厅墙面漆");
    expect(wrapper.text()).toContain("乳胶漆-暖白");
    expect(wrapper.text()).toContain("橡木餐桌");
  });
});
