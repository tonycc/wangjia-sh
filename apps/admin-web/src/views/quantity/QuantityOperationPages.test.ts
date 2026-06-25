import { createPinia, setActivePinia } from "pinia";
import { flushPromises, shallowMount } from "@vue/test-utils";
import { beforeEach, describe, expect, it, vi } from "vitest";
import QuantityExportManagement from "./QuantityExportManagement.vue";
import QuantityMaterialMatching from "./QuantityMaterialMatching.vue";
import QuantitySyncFailures from "./QuantitySyncFailures.vue";
import QuantityVersionManagement from "./QuantityVersionManagement.vue";
import ExportDialog from "./ExportDialog.vue";
import PartTable from "./PartTable.vue";
import SkuMappingDialog from "./SkuMappingDialog.vue";
import SyncFailurePanel from "./SyncFailurePanel.vue";
import VersionCompare from "./VersionCompare.vue";

const push = vi.fn();
vi.mock("vue-router", () => ({ useRouter: () => ({ push }) }));

function mountPage(component: object) {
  return shallowMount(component, { props: { sheetId: "quantity-sheet-001" } });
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
    expect(wrapper.findComponent(SkuMappingDialog).exists()).toBe(true);
  });

  it("loads version comparison in its own page", async () => {
    const wrapper = mountPage(QuantityVersionManagement);
    await flushPromises();

    expect(wrapper.text()).toContain("运营版本");
    expect(wrapper.findComponent(VersionCompare).exists()).toBe(true);
  });

  it("opens detail and material matching from the version list", async () => {
    const wrapper = mountPage(QuantityVersionManagement);
    await flushPromises();

    expect(wrapper.text()).toContain("版本列表");
    expect(wrapper.text()).toContain("模型 V2");
    expect(wrapper.text()).toContain("运营 V2");

    const buttons = wrapper.findAll("button");
    const detailButton = buttons.find((button) => button.text() === "详情");
    const matchingButton = buttons.find((button) => button.text() === "物料匹配");

    await detailButton?.trigger("click");
    await matchingButton?.trigger("click");

    expect(push).toHaveBeenCalledWith({
      path: "/supply/quantities/quantity-sheet-001",
      query: { operationVersionId: "operation-v2" },
    });
    expect(push).toHaveBeenCalledWith({
      path: "/supply/quantities/quantity-sheet-001/material-matching",
      query: { operationVersionId: "operation-v2" },
    });
  });

  it("loads export management in its own page", async () => {
    const wrapper = mountPage(QuantityExportManagement);
    await flushPromises();

    expect(wrapper.text()).toContain("导出管理");
    expect(wrapper.findComponent(ExportDialog).exists()).toBe(true);
  });

  it("loads retry controls in its own page", async () => {
    const wrapper = mountPage(QuantitySyncFailures);
    await flushPromises();

    expect(wrapper.text()).toContain("同步异常");
    expect(wrapper.findComponent(SyncFailurePanel).exists()).toBe(true);
  });
});
