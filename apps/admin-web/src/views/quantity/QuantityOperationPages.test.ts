// 样例仅作为组件测试夹具，运行时仓库始终调用真实 API。
vi.mock("../../quantity/quantityRepository", async () => {
  const { createMockQuantityRepository } = await import("../../quantity/mockQuantityRepository");
  return { quantityRepository: createMockQuantityRepository() };
});
import { createPinia, setActivePinia } from "pinia";
import ElementPlus, { ElCheckbox } from "element-plus";
import { flushPromises, mount, shallowMount } from "@vue/test-utils";
import { beforeEach, describe, expect, it, vi } from "vitest";
import QuantityExportManagement from "./QuantityExportManagement.vue";
import QuantityMaterialMatching from "./QuantityMaterialMatching.vue";
import QuantityVersionManagement from "./QuantityVersionManagement.vue";
import ExportDialog from "./ExportDialog.vue";
import PartTable from "./PartTable.vue";
import { useQuantityStore } from "../../stores/quantity";
import { useIdentityStore } from "../../stores/identity";
import type { MeResponse } from "../../api/client";

const push = vi.fn();
vi.mock("vue-router", () => ({ useRouter: () => ({ push }) }));

function mountPage(component: object) {
  return shallowMount(component, { props: { sheetId: "quantity-sheet-001" } });
}

function mountVersionPage() {
  return mount(QuantityVersionManagement, {
    props: { sheetId: "quantity-sheet-001" },
    global: { plugins: [ElementPlus] },
  });
}

describe("quantity operation pages", () => {
  beforeEach(() => {
    setActivePinia(createPinia());
    push.mockReset();
  });

  it("loads part matching in its own page", async () => {
    const wrapper = mountPage(QuantityMaterialMatching);
    await flushPromises();

    expect(wrapper.text()).toContain("物料匹配");
    expect(wrapper.findComponent(PartTable).exists()).toBe(true);
  });

  it("loads export management in its own page", async () => {
    const wrapper = mountPage(QuantityExportManagement);
    await flushPromises();

    expect(wrapper.text()).toContain("导出管理");
    expect(wrapper.findComponent(ExportDialog).exists()).toBe(true);
  });

  it("renders version list and opens detail / material matching per version", async () => {
    const wrapper = mountVersionPage();
    await flushPromises();

    // sheet-001 最新运营版本为 operation-v2（draft），模型为 model-v2
    expect(wrapper.text()).toContain("运营 V2");
    expect(wrapper.text()).toContain("模型 V2");

    await wrapper.get('[data-action="detail"]').trigger("click");
    await wrapper.get('[data-action="material-matching"]').trigger("click");

    expect(push).toHaveBeenCalledWith({
      path: "/supply/quantities/quantity-sheet-001",
      query: { operationVersionId: "operation-v2", from: "versions" },
    });
    expect(push).toHaveBeenCalledWith({
      path: "/supply/quantities/quantity-sheet-001/material-matching",
      query: { operationVersionId: "operation-v2" },
    });
  });

  it("shows matching progress and a publish action for draft versions", async () => {
    const identity = useIdentityStore();
    identity.me = { permissions: ["quantity:write"] } as unknown as MeResponse;

    const wrapper = mountVersionPage();
    await flushPromises();

    // sheet-001 两个运营版本均继承 sample 快照：3 部品中 2 个已匹配
    expect(wrapper.findAll('[data-action="match-progress"]').length).toBe(2);
    expect(wrapper.text()).toContain("2/3");
    expect(wrapper.text()).toContain("67%");
    // operation-v2 为草稿，提供发布入口；operation-v1 已发布，无发布入口
    expect(wrapper.findAll('[data-action="publish"]').length).toBe(1);
  });

  it("caps compare selection at two and loads comparison", async () => {
    const wrapper = mountVersionPage();
    await flushPromises();

    // 未选择时不显示对比入口
    expect(wrapper.find('[data-action="compare"]').exists()).toBe(false);

    const checkboxes = wrapper.findAllComponents(ElCheckbox);
    expect(checkboxes.length).toBe(2);
    await checkboxes[0].setValue(true);
    await checkboxes[1].setValue(true);
    await flushPromises();

    const compareBtn = wrapper.get('[data-action="compare"]');
    expect(compareBtn.attributes("disabled")).toBeFalsy();

    const store = useQuantityStore();
    await compareBtn.trigger("click");
    await flushPromises();

    expect(store.comparison).not.toBeNull();
    expect(store.comparison?.changed?.length).toBeGreaterThan(0);
  });
});
