import { createPinia, setActivePinia } from "pinia";
import ElementPlus from "element-plus";
import { mount, flushPromises } from "@vue/test-utils";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { useIdentityStore } from "../../stores/identity";
import QuantitySyncRecords from "./QuantitySyncRecords.vue";

const push = vi.fn();
vi.mock("vue-router", () => ({ useRouter: () => ({ push }) }));
vi.mock("../../quantity/syncRecordRepository", async () => {
  const { createMockQuantityRepository } = await import("../../quantity/mockQuantityRepository");
  return { syncRecordRepository: createMockQuantityRepository() };
});

describe("QuantitySyncRecords", () => {
  beforeEach(() => {
    setActivePinia(createPinia());
    const identity = useIdentityStore();
    vi.spyOn(identity, "hasPermission").mockImplementation((code) =>
      code === "quantity:sync:read" || code === "quantity:read",
    );
    push.mockReset();
  });

  it("renders the sync record list with success and failure rows", async () => {
    const wrapper = mount(QuantitySyncRecords, { global: { plugins: [ElementPlus] } });
    await flushPromises();

    expect(wrapper.find(".data-table").exists()).toBe(true);
    // 最近推送排在最前：sync-008（翠湖 003，成功）
    expect(wrapper.text()).toContain("XM-20260625-001");
    expect(wrapper.text()).toContain("翠湖天地精装");
    expect(wrapper.text()).toContain("2026-06-26 00:12");
    expect(wrapper.text()).toContain("项目");
    expect(wrapper.text()).toContain("设计师账号");
    expect(wrapper.text()).toContain("designer01");
    expect(wrapper.text()).toContain("组件数");
    expect(wrapper.text()).toContain("81");
    expect(wrapper.text()).not.toContain("项目 / 设计");
    expect(wrapper.text()).not.toContain("来源版本");
    expect(wrapper.text()).not.toContain("组件 / 面 / 部品");
    expect(wrapper.text()).toContain("成功");
    expect(wrapper.text()).toContain("失败");
    expect(wrapper.text()).toContain("V1.0");
    expect(wrapper.text()).toContain("首次同步模型算量数据");
    // 失败行展示异常码与原因
    expect(wrapper.text()).toContain("INGEST_PAYLOAD_TOO_LARGE");
    expect(wrapper.text()).toContain("推送数据超过单次最大体积限制");
    // 成功行展示「查看算量单」，失败且无 sheet 的行不展示
    expect(wrapper.find('[data-action="goto-sheet"]').exists()).toBe(true);
    expect(wrapper.find('[data-action="view-payload"]').exists()).toBe(true);
  });

  it("filters rows by status tab", async () => {
    const wrapper = mount(QuantitySyncRecords, { global: { plugins: [ElementPlus] } });
    await flushPromises();

    // 全部：9 条
    expect(wrapper.findAll(".el-table__row")).toHaveLength(9);

    // 切到「失败」：只剩 3 条失败记录
    const tabs = wrapper.findAll(".status-tab");
    await tabs[2].trigger("click");
    await flushPromises();
    expect(wrapper.findAll(".el-table__row")).toHaveLength(3);
    expect(wrapper.text()).toContain("INGEST_PAYLOAD_TOO_LARGE");
    expect(wrapper.text()).toContain("INGEST_AUTH_TOKEN_INVALID");

    // 切到「成功」：6 条成功记录
    await tabs[1].trigger("click");
    await flushPromises();
    expect(wrapper.findAll(".el-table__row")).toHaveLength(6);
  });

  it("navigates to the record detail page when viewing raw payload", async () => {
    const wrapper = mount(QuantitySyncRecords, { global: { plugins: [ElementPlus] } });
    await flushPromises();

    await wrapper.get('[data-action="view-payload"]').trigger("click");

    // 跳转到同步记录详情页，路径包含记录 id
    expect(push).toHaveBeenCalledTimes(1);
    expect(push).toHaveBeenCalledWith(
      expect.stringMatching(/\/supply\/quantities\/sync-records\/sync-\d+/),
    );
  });

  it("navigates to the quantity sheet for a successful record", async () => {
    const wrapper = mount(QuantitySyncRecords, { global: { plugins: [ElementPlus] } });
    await flushPromises();

    await wrapper.get('[data-action="goto-sheet"]').trigger("click");
    expect(push).toHaveBeenCalledWith({
      path: expect.stringMatching(/\/supply\/quantities\/quantity-sheet-\d+/),
      query: { from: "sync-records" },
    });
  });

  it("searches by project code keyword", async () => {
    const wrapper = mount(QuantitySyncRecords, { global: { plugins: [ElementPlus] } });
    await flushPromises();

    await wrapper.get('input[placeholder="搜索项目编号、设计名称或设计师账号"]').setValue("XM-20260621");
    await wrapper.get(".el-button--primary").trigger("click");
    await flushPromises();

    // 钱江府二期有 2 条推送记录（一成一败）
    expect(wrapper.text()).toContain("XM-20260621-001");
    expect(wrapper.text()).toContain("钱江府二期");
    expect(wrapper.text()).not.toContain("XM-20260625-001");
  });
});
