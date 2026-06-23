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
});
