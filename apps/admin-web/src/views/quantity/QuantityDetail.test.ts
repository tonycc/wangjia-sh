import ElementPlus, { ElSelect, ElOption, ElCheckbox } from "element-plus";
import { useIdentityStore } from "../../stores/identity";
import { useQuantityStore } from "../../stores/quantity";
import { quantityRepository } from "../../quantity/quantityRepository";
import type { QuantityPart } from "../../quantity/quantity.types";
// 样例仅作为组件测试夹具，运行时仓库始终调用真实 API。
vi.mock("../../quantity/quantityRepository", async () => {
  const { createMockQuantityRepository } = await import("../../quantity/mockQuantityRepository");
  return { quantityRepository: createMockQuantityRepository() };
});
import { createPinia, setActivePinia } from "pinia";
import { flushPromises, mount } from "@vue/test-utils";
import { beforeEach, describe, expect, it, vi } from "vitest";
import QuantityDetail from "./QuantityDetail.vue";
import ExportDialog from "./ExportDialog.vue";
import PartTable from "./PartTable.vue";
import VersionCompare from "./VersionCompare.vue";

const push = vi.fn();
const replace = vi.fn();
const currentRoute = { value: { query: {} as Record<string, string> } };
vi.mock("vue-router", () => ({ useRouter: () => ({ push, replace, currentRoute }) }));

function productMatchParts(base: QuantityPart): QuantityPart[] {
  const unpriced = {
    ...base, project_product_id: null, project_product_code: null, catalog_code: null,
    product_name: null, mapped_sku_id: null, mapped_sku_name: null, unit_price: null, subtotal: null,
  };
  return [
    { ...unpriced, id: "project-only", component_name: "客厅龙头", project_product_id: "pp-03",
      project_product_code: "ST-03", catalog_code: "CAT-BATH-03", product_name: "项目洗面龙头" },
    { ...unpriced, id: "project-and-sku", component_name: "主卫龙头", project_product_id: "pp-04",
      project_product_code: "ST-04", catalog_code: "CAT-BATH-04", product_name: "项目淋浴龙头",
      mapped_sku_id: "sku-04", mapped_sku_name: "恒温规格SKU", unit_price: "10.00", subtotal: "20.00" },
    { ...unpriced, id: "legacy-sku", component_name: "旧款洗菜盆", mapped_sku_id: "sku-legacy", mapped_sku_name: "旧款厨房产品" },
    { ...unpriced, id: "unmatched", component_name: "待选门板" },
  ];
}

describe("QuantityDetail", () => {
  beforeEach(() => {
    setActivePinia(createPinia());
    push.mockReset();
    replace.mockReset();
    currentRoute.value.query = {};
  });

  it("is a read-only quantity review page", async () => {
    const wrapper = mount(QuantityDetail, { props: { sheetId: "quantity-sheet-001" }, global: { plugins: [ElementPlus] } });
    await flushPromises();

    expect(wrapper.text()).toContain("云栖样板间");
    expect(wrapper.findComponent(PartTable).exists()).toBe(false);
    expect(wrapper.findComponent(ExportDialog).exists()).toBe(false);
    expect(wrapper.findComponent(VersionCompare).exists()).toBe(false);
    expect(wrapper.text()).not.toContain("查看差异");
    expect(wrapper.find(".el-table__header").text()).not.toContain("产品单价");
    expect(wrapper.find(".el-table__header").text()).not.toContain("总价");
  });

  it("shows one row per part with original units and no duplicate summary", async () => {
    const wrapper = mount(QuantityDetail, { props: { sheetId: "quantity-sheet-001" }, global: { plugins: [ElementPlus] } });
    await flushPromises();
    const store = useQuantityStore();
    const base = store.currentSheet!.parts[0];
    store.currentSheet!.parts = [
      { ...base, id: "a", name: "面积", material_tag: "面积", unit: "m2", quantity: "0", subtotal: undefined },
      { ...base, id: "b", unit: "m", quantity: "1.25", subtotal: undefined },
      { ...base, id: "c", unit: "mm", quantity: "250", subtotal: undefined },
    ];
    await flushPromises();
    const rows = wrapper.findAll(".el-table__body tbody tr");
    expect(rows).toHaveLength(3);
    expect(rows[0].text()).toContain("0");
    expect(rows[0].text()).toContain("㎡");
    expect(rows[0].find("small").exists()).toBe(false);
    expect(rows[1].text()).toContain("1.25");
    expect(rows[2].text()).toContain("250");
    expect(wrapper.find(".tree-toggle").exists()).toBe(false);
    wrapper.unmount();
  });

  it("distinguishes missing, partial and zero pricing", async () => {
    vi.spyOn(useIdentityStore(), "hasPermission").mockReturnValue(true);
    const wrapper = mount(QuantityDetail, { props: { sheetId: "quantity-sheet-001", embedded: true }, global: { plugins: [ElementPlus] } });
    await flushPromises();
    const store = useQuantityStore();
    const base = store.currentSheet!.parts[0];
    store.currentSheet!.parts = [{ ...base, unit_price: undefined, subtotal: undefined }];
    await flushPromises();
    expect(wrapper.find(".inline-total").text()).toContain("待计价");
    expect(wrapper.find(".el-table__header").text()).toContain("产品单价");
    expect(wrapper.find(".el-table__header").text()).toContain("总价");
    expect(wrapper.find(".el-table__body").text()).toContain("待计价");
    store.currentSheet!.parts.push({ ...base, id: "priced", subtotal: "0" });
    await flushPromises();
    expect(wrapper.find(".inline-total").text()).toContain("部分计价");
    store.currentSheet!.parts = [{ ...base, unit_price: "0", subtotal: "0" }];
    store.currentSheet!.total_amount = "0";
    await flushPromises();
    expect(wrapper.find(".inline-total").text()).toBe("方案总价 0");
    const cells = wrapper.findAll(".el-table__body tbody tr td");
    expect(cells[5].text()).toBe("0");
    expect(cells[6].text()).toBe("0");
    wrapper.unmount();
  });

  it("combines component and product filters and resets them", async () => {
    const wrapper = mount(QuantityDetail, { props: { sheetId: "quantity-sheet-001" }, global: { plugins: [ElementPlus] } });
    await flushPromises();
    const store = useQuantityStore();
    const base = store.currentSheet!.parts[0];
    store.currentSheet!.parts = [
      { ...base, id: "a", component_name: "客厅墙面", mapped_sku_id: "sku", mapped_sku_name: "白色乳胶漆" },
      { ...base, id: "b", component_name: "卧室墙面", mapped_sku_id: "sku", mapped_sku_name: "白色乳胶漆" },
      { ...base, id: "c", component_name: "客厅地面", mapped_sku_id: undefined, mapped_sku_name: undefined },
    ];
    await wrapper.get('input[aria-label="搜索组件名称"]').setValue(" 客厅 ");
    await wrapper.get('input[aria-label="搜索匹配产品"]').setValue("乳胶漆");
    expect(wrapper.findAll(".el-table__body tbody tr")).toHaveLength(1);
    expect(wrapper.find(".el-table__body").text()).toContain("客厅墙面");
    wrapper.findComponent(ElCheckbox).vm.$emit("update:modelValue", true);
    await flushPromises();
    expect(wrapper.text()).toContain("没有符合筛选条件的明细");
    await wrapper.findAll("button").find((button) => button.text() === "重置")!.trigger("click");
    expect(wrapper.findAll(".el-table__body tbody tr")).toHaveLength(3);
    wrapper.findComponent(ElCheckbox).vm.$emit("update:modelValue", true);
    await flushPromises();
    expect(wrapper.findAll(".el-table__body tbody tr")).toHaveLength(1);
    expect(wrapper.find(".el-table__body").text()).toContain("客厅地面");
    wrapper.unmount();
  });

  it("shows project products before SKU details without creating prices or SKU mappings", async () => {
    vi.spyOn(useIdentityStore(), "hasPermission").mockReturnValue(true);
    const wrapper = mount(QuantityDetail, { props: { sheetId: "quantity-sheet-001" }, global: { plugins: [ElementPlus] } });
    await flushPromises();
    const store = useQuantityStore();
    store.currentSheet!.parts = productMatchParts(store.currentSheet!.parts[0]);
    await flushPromises();

    const rows = wrapper.findAll(".el-table__body tbody tr");
    expect(rows).toHaveLength(4);
    const productCells = rows.map((row) => row.findAll("td")[4]);
    expect(productCells[0].text()).toContain("项目洗面龙头");
    expect(productCells[0].findAll("small").map((node) => node.text())).toEqual(["项目产品编码：ST-03", "产品编码：CAT-BATH-03"]);
    expect(productCells[0].text()).not.toContain("未匹配");
    expect(productCells[1].text()).toContain("项目淋浴龙头");
    expect(productCells[1].findAll("small").map((node) => node.text())).toContain("SKU：恒温规格SKU");
    expect(productCells[2].text()).toBe("旧款厨房产品");
    expect(productCells[3].text()).toBe("未匹配产品");
    expect(rows[0].findAll("td")[5].text()).toBe("待计价");
    expect(rows[0].findAll("td")[6].text()).toBe("待计价");
    expect(rows[1].findAll("td")[5].text()).toBe("10.00");
    expect(store.currentSheet!.parts[0].mapped_sku_id).toBeNull();
    expect(store.currentSheet!.parts[0].unit_price).toBeNull();
    wrapper.unmount();
  });

  it("searches project product names and both codes plus SKU names and filters truly unmatched rows", async () => {
    const wrapper = mount(QuantityDetail, { props: { sheetId: "quantity-sheet-001" }, global: { plugins: [ElementPlus] } });
    await flushPromises();
    const store = useQuantityStore();
    store.currentSheet!.parts = productMatchParts(store.currentSheet!.parts[0]);
    await flushPromises();
    const search = wrapper.get('input[aria-label="搜索匹配产品"]');
    for (const [keyword, expected] of [
      ["项目洗面", "客厅龙头"], [" st-03 ", "客厅龙头"], ["cat-bath-03", "客厅龙头"],
      ["恒温规格SKU", "主卫龙头"], ["旧款厨房", "旧款洗菜盆"],
    ]) {
      await search.setValue(keyword);
      expect(wrapper.findAll(".el-table__body tbody tr")).toHaveLength(1);
      expect(wrapper.find(".el-table__body").text()).toContain(expected);
    }
    await search.setValue("");
    wrapper.findComponent(ElCheckbox).vm.$emit("update:modelValue", true);
    await flushPromises();
    expect(wrapper.findAll(".el-table__body tbody tr")).toHaveLength(1);
    expect(wrapper.find(".el-table__body").text()).toContain("待选门板");
    expect(wrapper.find(".el-table__header").text()).not.toContain("产品单价");
    wrapper.unmount();
  });

  it("loads each version's own project association and clears matching filters when switching", async () => {
    const initial = await quantityRepository.getSheet("quantity-sheet-001");
    const cases = productMatchParts(initial.parts[0]);
    const getSheet = vi.spyOn(quantityRepository, "getSheet")
      .mockResolvedValueOnce({ ...initial, parts: [cases[0]] })
      .mockResolvedValueOnce({ ...initial, parts: [cases[2], cases[3]] });
    const wrapper = mount(QuantityDetail, { props: { sheetId: "quantity-sheet-001", operationVersionId: "operation-v2" }, global: { plugins: [ElementPlus] } });
    await flushPromises();
    expect(wrapper.find(".el-table__body").text()).toContain("项目洗面龙头");
    expect(wrapper.find(".el-table__body").text()).toContain("ST-03");
    expect(useQuantityStore().currentSheet!.parts[0].project_product_id).toBe("pp-03");
    expect(useQuantityStore().currentSheet!.parts[0].unit_price).toBeUndefined();
    await wrapper.get('input[aria-label="搜索匹配产品"]').setValue("ST-03");
    wrapper.findComponent(ElCheckbox).vm.$emit("update:modelValue", true);

    await wrapper.setProps({ operationVersionId: "operation-v1" });
    await flushPromises();

    expect(getSheet).toHaveBeenLastCalledWith("quantity-sheet-001", "operation-v1");
    expect((wrapper.get('input[aria-label="搜索匹配产品"]').element as HTMLInputElement).value).toBe("");
    expect(wrapper.findComponent(ElCheckbox).props("modelValue")).toBe(false);
    expect(wrapper.findAll(".el-table__body tbody tr")).toHaveLength(2);
    expect(wrapper.find(".el-table__body").text()).toContain("旧款厨房产品");
    expect(wrapper.find(".el-table__body").text()).not.toContain("项目洗面龙头");
    getSheet.mockRestore();
    wrapper.unmount();
  });

  it("groups operation versions by model and switches the selected detail", async () => {
    const wrapper = mount(QuantityDetail, { props: { sheetId: "quantity-sheet-001" }, global: { plugins: [ElementPlus] } });
    await flushPromises();

    const selector = wrapper.findComponent(ElSelect);
    expect(selector.props("modelValue")).toBe("operation-v2");
    const options = wrapper.findAllComponents(ElOption);
    expect(options.map((option) => option.props("label"))).toEqual([
      "模型 V2 · 运营 V2（草稿）", "模型 V1 · 运营 V1（已发布）",
    ]);
    expect(replace).not.toHaveBeenCalled();
    selector.vm.$emit("update:modelValue", "operation-v1");
    expect(replace).toHaveBeenCalledWith({
      query: expect.objectContaining({ operationVersionId: "operation-v1" }),
    });
  });

  it("switches versions inside the project tab without changing its route", async () => {
    const wrapper = mount(QuantityDetail, { props: { sheetId: "quantity-sheet-001", embedded: true }, global: { plugins: [ElementPlus] } });
    await flushPromises();
    expect(wrapper.find(".sheet-heading").exists()).toBe(false);
    expect(wrapper.find(".panel-heading").exists()).toBe(false);
    expect(wrapper.text()).not.toContain("运营版本在各模型下独立编号");
    expect(wrapper.find(".detail-count").exists()).toBe(true);
    wrapper.findComponent(ElSelect).vm.$emit("update:modelValue", "operation-v1");
    await flushPromises();
    expect(wrapper.text()).toContain("32.50");
    expect(wrapper.findComponent(ElSelect).props("modelValue")).toBe("operation-v1");
    expect(replace).not.toHaveBeenCalled();
    wrapper.unmount();
  });

  it("reloads detail content when the active operation version changes", async () => {
    const wrapper = mount(QuantityDetail, { props: { sheetId: "quantity-sheet-001" }, global: { plugins: [ElementPlus] } });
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
