import { createPinia, setActivePinia } from "pinia";
import ElementPlus from "element-plus";
import { mount, flushPromises } from "@vue/test-utils";
import { beforeEach, describe, expect, it } from "vitest";
import QuantitySyncRecordDetail from "./QuantitySyncRecordDetail.vue";

describe("QuantitySyncRecordDetail", () => {
  beforeEach(() => {
    setActivePinia(createPinia());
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

    // 原始数据展示推送过来的模型组件结构：组件汇总行 + 面 / 部品明细行
    expect(wrapper.find(".quantity-component-table").exists()).toBe(true);
    // sheet-001 有 2 个组件：component-living、component-dining
    expect(wrapper.findAll(".component-row").length).toBe(2);
    // 面 + 部品明细行：living 2 面 + 2 部品，dining 1 面 + 1 部品 = 6
    expect(wrapper.findAll(".part-row").length).toBe(6);
    expect(wrapper.text()).toContain("组件 component-living");
    expect(wrapper.text()).toContain("组件 component-dining");
    expect(wrapper.text()).toContain("客厅地砖");
    expect(wrapper.text()).toContain("餐桌");
    expect(wrapper.text()).toContain("30.95 ㎡");
    expect(wrapper.text()).toContain("1 张");
    // 组件 / 面 / 部品计数
    expect(wrapper.text()).toContain("2 个组件");
    expect(wrapper.text()).toContain("3 面");
    expect(wrapper.text()).toContain("3 部品");

    // 原始 JSON 折叠块存在
    expect(wrapper.find(".raw-json").exists()).toBe(true);
    expect(wrapper.text()).toContain("查看原始 JSON");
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
    // 失败且未落库：关联算量单显示「未落库」
    expect(wrapper.text()).toContain("未落库");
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
