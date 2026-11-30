import { useQuantityStore } from "../../stores/quantity";
import { createPinia, setActivePinia } from "pinia";
import ElementPlus from "element-plus";
import { mount, flushPromises } from "@vue/test-utils";
import { beforeEach, describe, expect, it, vi } from "vitest";
import QuantitySyncRecordDetail from "./QuantitySyncRecordDetail.vue";

vi.mock("../../quantity/syncRecordRepository", async () => {
  const { createMockQuantityRepository } = await import("../../quantity/mockQuantityRepository");
  return { syncRecordRepository: createMockQuantityRepository() };
});

describe("QuantitySyncRecordDetail", () => {
  beforeEach(() => {
    setActivePinia(createPinia());
  });

  it("renders API m2 quantities in the area column", async () => {
    const wrapper = mount(QuantitySyncRecordDetail, {
      props: { recordId: "sync-001" }, global: { plugins: [ElementPlus] },
    });
    await flushPromises();
    const record = useQuantityStore().currentSyncRecord!;
    const component = record.payload.model![0];
    component.parts = [{ ...component.parts![0], unit: "m2", quantity: "2.50" }];
    await flushPromises();
    const cells = wrapper.find("tr.component-row").findAll("td");
    expect(cells[7].text()).toBe("2.50");
    expect(cells[10].text()).toBe("-");
    wrapper.unmount();
  });

  it("renders the summary header and raw payload table for a successful record", async () => {
    const wrapper = mount(QuantitySyncRecordDetail, {
      props: { recordId: "sync-001" },
      global: { plugins: [ElementPlus] },
    });
    await flushPromises();

    // 汇总表头：项目编号、设计名称、状态标签
    expect(wrapper.find(".summary-panel").exists()).toBe(true);
    expect(wrapper.text()).toContain("XM-20260618-001");
    expect(wrapper.text()).toContain("云栖样板间 A 户型");
    expect(wrapper.text()).toContain("成功");
    expect(wrapper.text()).toContain("V1.0");
    expect(wrapper.text()).toContain("首次同步模型算量数据");
    expect(wrapper.text()).toContain("组件2 个");
    expect(wrapper.text()).not.toContain("组件 / 面 / 部品");
    expect(wrapper.text()).not.toContain("SU 插件版本");
    expect(wrapper.text()).not.toContain("模型标识");
    expect(wrapper.text()).not.toContain("原始文件大小");
    expect(wrapper.text()).not.toContain("校验摘要");
    expect(wrapper.text()).not.toContain("关联算量单");

    // 原始数据按组件汇总展示，不再展开面 / 部品子行
    const table = wrapper.find(".quantity-component-table");
    expect(table.exists()).toBe(true);
    // sheet-001 有 2 个组件：客厅、餐厅
    expect(wrapper.findAll(".component-row").length).toBe(2);
    expect(wrapper.findAll(".part-row").length).toBe(0);
    expect(wrapper.findAll("tr.component-row")[0].text()).toContain("客厅");
    expect(wrapper.findAll("tr.component-row")[1].text()).toContain("餐厅");
    expect(table.text()).not.toContain("component-living");
    expect(table.text()).not.toContain("1.1");
    expect(table.text()).not.toContain("0 面");
    expect(table.text()).not.toContain("2 部品");
    expect(table.text()).not.toContain("汇总");
    expect(table.text()).toContain("按面积");
    expect(table.text()).toContain("按个数");
    expect(table.text()).toContain("110.50");
    expect(table.text()).toContain("1.00");
    // 组件计数
    expect(wrapper.text()).toContain("2 个组件");

    // 原始 JSON 折叠块存在
    expect(wrapper.find(".raw-json").exists()).toBe(true);
    expect(wrapper.text()).toContain("查看原始推送 JSON");
  });

  it("shows the error reason for a failed record", async () => {
    const wrapper = mount(QuantitySyncRecordDetail, {
      props: { recordId: "sync-009" },
      global: { plugins: [ElementPlus] },
    });
    await flushPromises();

    expect(wrapper.text()).toContain("失败");
    expect(wrapper.text()).toContain("INGEST_PAYLOAD_TOO_LARGE");
    expect(wrapper.text()).toContain("推送数据超过单次最大体积限制");
    // 体积超限未解析出模型结构：原始数据区展示空态
    expect(wrapper.text()).toContain("暂无模型组件数据");
    expect(wrapper.findAll(".component-row").length).toBe(0);
  });

  it("reloads when the record id prop changes", async () => {
    const wrapper = mount(QuantitySyncRecordDetail, {
      props: { recordId: "sync-001" },
      global: { plugins: [ElementPlus] },
    });
    await flushPromises();
    expect(wrapper.text()).toContain("云栖样板间 A 户型");

    await wrapper.setProps({ recordId: "sync-008" });
    await flushPromises();
    expect(wrapper.text()).toContain("翠湖天地精装");
    expect(wrapper.text()).toContain("XM-20260625-001");
  });
});
