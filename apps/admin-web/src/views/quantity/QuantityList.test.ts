// 样例仅作为组件测试夹具，运行时仓库始终调用真实 API。
vi.mock("../../quantity/quantityRepository", async () => {
  const { createMockQuantityRepository } = await import("../../quantity/mockQuantityRepository");
  return { quantityRepository: createMockQuantityRepository() };
});
import { createPinia, setActivePinia } from "pinia";
import ElementPlus, { ElCheckbox } from "element-plus";
import { mount, flushPromises } from "@vue/test-utils";
import { beforeEach, describe, expect, it, vi } from "vitest";
import QuantityList from "./QuantityList.vue";
import { useIdentityStore } from "../../stores/identity";
import type { MeResponse } from "../../api/client";

const push = vi.fn();
vi.mock("vue-router", () => ({ useRouter: () => ({ push }) }));

const SEARCH_INPUT = 'input[placeholder="搜索项目名称或编号"]';

describe("QuantityList", () => {
  beforeEach(() => {
    setActivePinia(createPinia());
    push.mockReset();
  });

  it("renders compact mock data and shows an empty state after filtering", async () => {
    const wrapper = mount(QuantityList, { global: { plugins: [ElementPlus] } });
    await flushPromises();

    expect(wrapper.find(".data-table").exists()).toBe(true);
    expect(wrapper.text()).toContain("云栖样板间");
    expect(wrapper.text()).toContain("望江府全屋改造");
    expect(wrapper.text()).toContain("云栖样板间现代轻奢方案");
    expect(wrapper.text()).toContain("望江府主卧改造方案");
    expect(wrapper.text()).toContain("已匹配 2/3");
    expect(wrapper.text()).toContain("未匹配 1");
    expect(wrapper.text()).toContain("匹配率 67%");
    expect(wrapper.text()).not.toContain("--");
    expect(wrapper.text()).not.toContain("同步状态");
    expect(wrapper.text()).not.toContain("同步失败");
    expect(wrapper.text()).not.toContain("主卧模型缺少墙面面积数据");
    expect(wrapper.text()).not.toContain("Not Found");

    await wrapper.get(SEARCH_INPUT).setValue("没有匹配");
    await wrapper.get(".el-button--primary").trigger("click");
    await flushPromises();

    expect(wrapper.text()).toContain("暂无算量单");
  });

  it("opens quantity workflows from the action column", async () => {
    const identity = useIdentityStore();
    identity.me = { permissions: ["quantity:read", "quantity:export"] } as unknown as MeResponse;
    const wrapper = mount(QuantityList, { global: { plugins: [ElementPlus] } });
    await flushPromises();

    expect(wrapper.text()).toContain("查看详情");
    expect(wrapper.find('[data-action="material-matching"]').exists()).toBe(false);
    expect(wrapper.find('[data-action="versions"]').exists()).toBe(true);
    expect(wrapper.find('[data-action="exports"]').exists()).toBe(true);
    expect(wrapper.get('[data-action="exports"]').text()).toBe("导出");

    await wrapper.get('[data-action="versions"]').trigger("click");
    expect(push).toHaveBeenCalledWith("/supply/quantities/quantity-sheet-001/versions");
  });

  it("filters rows by operation version status tab and pending toggle", async () => {
    const wrapper = mount(QuantityList, { global: { plugins: [ElementPlus] } });
    await flushPromises();

    // 默认「全部」：草稿与已发布都可见
    expect(wrapper.text()).toContain("云栖样板间");
    expect(wrapper.text()).toContain("翠湖天地精装");

    const tabs = wrapper.findAll(".status-tab");
    // 「已发布」仅剩 published 运营版本（翠湖 003、钱江 006）
    await tabs[2].trigger("click");
    await flushPromises();
    expect(wrapper.text()).toContain("翠湖天地精装");
    expect(wrapper.text()).toContain("钱江府二期");
    expect(wrapper.text()).not.toContain("云栖样板间");
    expect(wrapper.text()).not.toContain("望江府全屋改造");

    // 回到「全部」并勾选「仅待处理」：过滤掉全匹配且已发布的翠湖天地
    await tabs[0].trigger("click");
    await flushPromises();
    await wrapper.findComponent(ElCheckbox).setValue(true);
    await flushPromises();
    expect(wrapper.text()).not.toContain("翠湖天地精装");
    expect(wrapper.text()).toContain("云栖样板间");
  });

  it("renders operation version status as tags", async () => {
    const wrapper = mount(QuantityList, { global: { plugins: [ElementPlus] } });
    await flushPromises();

    // 001 最新运营版本为 draft，003 为 published
    expect(wrapper.text()).toContain("草稿");
    expect(wrapper.text()).toContain("已发布");
  });

  it("masks zero total amount as pending pricing for price readers", async () => {
    const identity = useIdentityStore();
    identity.me = { permissions: ["quantity:price:read"] } as unknown as MeResponse;

    const wrapper = mount(QuantityList, { global: { plugins: [ElementPlus] } });
    await flushPromises();

    // 005 有运营版本但总价 0.00 → 待计价（不能显示 0.00）
    expect(wrapper.text()).toContain("待计价");
    expect(wrapper.text()).not.toContain("0.00");
    // 003 全匹配已发布 → 显示金额
    expect(wrapper.text()).toContain("6547.00");
  });
});
