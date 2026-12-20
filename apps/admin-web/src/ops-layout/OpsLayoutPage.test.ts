import ElementPlus from "element-plus";
import { enableAutoUnmount, flushPromises, mount } from "@vue/test-utils";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import OpsLayoutPage from "./OpsLayoutPage.vue";

const {
  listSavedLayouts,
  listFloorPlanAreas,
  searchCommunities,
  searchFloorPlans,
  preparePlanSession,
  createDraftFromSession,
  deleteSavedLayout,
} = vi.hoisted(() => ({
  listSavedLayouts: vi.fn(),
  listFloorPlanAreas: vi.fn(),
  searchCommunities: vi.fn(),
  searchFloorPlans: vi.fn(),
  preparePlanSession: vi.fn(),
  createDraftFromSession: vi.fn(),
  deleteSavedLayout: vi.fn(),
}));

vi.mock("./client", async (importOriginal) => {
  const actual = await importOriginal<typeof import("./client")>();
  return {
    ...actual,
    listSavedLayouts,
    listFloorPlanAreas,
    searchCommunities,
    searchFloorPlans,
    preparePlanSession,
    createDraftFromSession,
    deleteSavedLayout,
  };
});

const openPlanWindow = vi.hoisted(() => vi.fn());
vi.mock("./handoff", async (importOriginal) => {
  const actual = await importOriginal<typeof import("./handoff")>();
  return {
    ...actual,
    openPlanWindow,
  };
});

vi.mock("element-plus", async (importOriginal) => {
  const actual = await importOriginal<typeof import("element-plus")>();
  return {
    ...actual,
    ElMessageBox: {
      ...actual.ElMessageBox,
      confirm: vi.fn().mockResolvedValue(true),
    },
  };
});

const plan = {
  plan_id: "plan-1",
  city: "上海",
  community_name: "阳光花园",
  name: "两室一厅",
  area_square_meters: 89,
  room_summary: "2室1厅",
  source: "kujiale",
};

const community = {
  community_id: "community-sz-sunshine",
  name: "阳光花园",
  province_id: 310000,
  province_name: "上海市",
  city_id: 310100,
  city_name: "上海市",
};

const saved = {
  layout_id: "layout-1",
  ...plan,
  version: 2,
  furniture_count: 3,
  thumbnail_url: "https://img.example/thumb.jpg",
  updated_at: "2026-10-20T08:00:00Z",
};

enableAutoUnmount(afterEach);

describe("OpsLayoutPage", () => {
  beforeEach(() => {
    listSavedLayouts.mockReset().mockResolvedValue({ total: 1, start: 0, num: 20, items: [saved] });
    listFloorPlanAreas.mockReset().mockResolvedValue({
      provinces: [
        {
          id: 310000,
          name: "上海市",
          cities: [{ id: 310100, name: "上海市" }],
        },
      ],
    });
    searchCommunities.mockReset();
    searchFloorPlans.mockReset();
    openPlanWindow.mockReset();
    preparePlanSession.mockReset().mockResolvedValue({
      plan,
      structureSnapshotId: "snap-1",
      snapshot: {},
      seed: null,
      version: 2,
      document: {
        walls: {},
        nodes: {},
        openings: {},
        rooms: {},
        furniture: {},
        structuralElements: {},
      },
      importIssues: [],
      roomEdits: {},
    });
    createDraftFromSession.mockReset().mockReturnValue({
      document: {
        walls: {},
        nodes: {},
        openings: {},
        rooms: {},
        furniture: {},
        structuralElements: {},
      },
      seedDisposition: "applied",
    });
    deleteSavedLayout.mockReset().mockResolvedValue(undefined);
  });

  it("searches communities first, then opens confirm window after picking a plan", async () => {
    searchCommunities.mockResolvedValue([community]);
    searchFloorPlans.mockResolvedValue({ total: 1, start: 0, num: 20, items: [plan] });
    const wrapper = mount(OpsLayoutPage, { global: { plugins: [ElementPlus] } });
    await flushPromises();

    expect(listSavedLayouts).toHaveBeenCalledWith({ keyword: undefined, start: 0, num: 20 });
    await wrapper.findAll("button").find((button) => button.text() === "添加户型")!.trigger("click");
    await flushPromises();
    expect(wrapper.text()).toContain("热门城市");

    await wrapper.findAll(".city-chip").find((button) => button.text() === "上海")!.trigger("click");
    const keywordInput = wrapper.find(".library-keyword input");
    await keywordInput.setValue("阳光");
    await wrapper.find(".library-search .el-button").trigger("click");
    await flushPromises();

    expect(searchCommunities).toHaveBeenCalledWith({ area_id: 310100, keyword: "阳光" });
    expect(searchFloorPlans).not.toHaveBeenCalled();
    expect(wrapper.text()).toContain("阳光花园");

    await wrapper.findAll(".community-row").find((button) => button.text().includes("阳光花园"))!.trigger("click");
    await flushPromises();
    expect(searchFloorPlans).toHaveBeenCalledWith(expect.objectContaining({
      area_id: 310100,
      community_id: "community-sz-sunshine",
      keyword: "阳光花园",
      start: 0,
      num: 20,
    }));
    expect(wrapper.text()).toContain("共 1 个户型符合筛选条件");

    await wrapper.find(".plan-card").trigger("click");
    expect(openPlanWindow).toHaveBeenCalledWith(
      expect.stringContaining("/supply/admin/plan-layouts/confirm?plan="),
    );
  });

  it("shows community name and opens preview drawer; edit opens new window; delete removes row", async () => {
    const wrapper = mount(OpsLayoutPage, { global: { plugins: [ElementPlus] } });
    await flushPromises();

    expect(wrapper.text()).toContain("阳光花园");
    expect(wrapper.find(".plan-thumb").attributes("src")).toBe("https://img.example/thumb.jpg");

    await wrapper.find(".plan-thumb-button").trigger("click");
    await flushPromises();
    expect(preparePlanSession).toHaveBeenCalled();
    expect(wrapper.find(".preview-toolbar").exists()).toBe(true);

    await wrapper.findAll("button").find((button) => button.text() === "编辑")!.trigger("click");
    expect(openPlanWindow).toHaveBeenCalledWith(
      expect.stringContaining("/supply/admin/plan-layouts/edit?plan="),
    );

    await wrapper.findAll("button").find((button) => button.text() === "删除")!.trigger("click");
    await flushPromises();
    expect(deleteSavedLayout).toHaveBeenCalledWith("layout-1", 2);
    expect(listSavedLayouts).toHaveBeenCalledTimes(2);
  });

  it("refreshes with the applied keyword when the page becomes visible again", async () => {
    const wrapper = mount(OpsLayoutPage, { global: { plugins: [ElementPlus] } });
    await flushPromises();
    await wrapper.find(".filter-bar input").setValue("尚未查询");

    listSavedLayouts.mockResolvedValue({ total: 1, start: 0, num: 20, items: [{ ...saved, furniture_count: 47 }] });
    document.dispatchEvent(new Event("visibilitychange"));
    await flushPromises();
    expect(listSavedLayouts).toHaveBeenLastCalledWith({ keyword: undefined, start: 0, num: 20 });
    expect(wrapper.text()).toContain("47");

    listSavedLayouts.mockRejectedValue(new Error("offline"));
    document.dispatchEvent(new Event("visibilitychange"));
    await flushPromises();
    expect(wrapper.text()).toContain("47");

    wrapper.unmount();
    const calls = listSavedLayouts.mock.calls.length;
    document.dispatchEvent(new Event("visibilitychange"));
    expect(listSavedLayouts).toHaveBeenCalledTimes(calls);
  });

  it("falls back to the last page with data after deleting the only row on the last page", async () => {
    listSavedLayouts.mockResolvedValue({ total: 21, start: 0, num: 20, items: [saved] });
    const wrapper = mount(OpsLayoutPage, { global: { plugins: [ElementPlus] } });
    await flushPromises();
    await wrapper.findAll(".el-pager .number")[1].trigger("click");
    await flushPromises();
    expect(listSavedLayouts).toHaveBeenLastCalledWith({ keyword: undefined, start: 20, num: 20 });

    listSavedLayouts.mockImplementation(async ({ start }: { start: number }) => ({
      total: 20, start, num: 20, items: start === 0 ? [saved] : [],
    }));
    await wrapper.findAll("button").find((button) => button.text() === "删除")!.trigger("click");
    await flushPromises();
    expect(listSavedLayouts).toHaveBeenLastCalledWith({ keyword: undefined, start: 0, num: 20 });
    expect(wrapper.text()).toContain("阳光花园");
  });

  describe("overlapping loads", () => {
    const pageOf = (total: number, ...names: string[]) => ({
      total, start: 0, num: 20, items: names.map((name) => ({ ...saved, layout_id: name, name })),
    });
    const deferred = () => {
      let resolve!: (value: unknown) => void;
      const promise = new Promise((onResolve) => { resolve = onResolve; });
      return { promise, resolve };
    };
    const returnToPage = () => document.dispatchEvent(new Event("visibilitychange"));
    const mountList = async () => {
      listSavedLayouts.mockResolvedValue(pageOf(41, "初始"));
      const wrapper = mount(OpsLayoutPage, { global: { plugins: [ElementPlus] } });
      await flushPromises();
      const goTo = (page: number) =>
        wrapper.findAll(".el-pager .number").find((item) => item.text() === String(page))!.trigger("click");
      const remove = () =>
        wrapper.findAll("button").find((button) => button.text() === "删除")!.trigger("click");
      const activePage = () => wrapper.find(".el-pager .is-active").text();
      return { wrapper, goTo, remove, activePage };
    };

    it("keeps the latest page when an earlier page responds last", async () => {
      const { wrapper, goTo, activePage } = await mountList();
      const second = deferred();
      listSavedLayouts.mockReturnValueOnce(second.promise).mockResolvedValueOnce(pageOf(41, "第三页"));
      await goTo(2);
      await goTo(3);
      await flushPromises();
      second.resolve(pageOf(41, "第二页"));
      await flushPromises();
      expect(activePage()).toBe("3");
      expect(wrapper.text()).toContain("第三页");
    });

    it("ignores the fallback of a reload the user has already left", async () => {
      const { goTo, remove, activePage } = await mountList();
      await goTo(3);
      await flushPromises();
      const reload = deferred();
      listSavedLayouts.mockReturnValueOnce(reload.promise);
      await remove();
      await flushPromises();
      listSavedLayouts.mockResolvedValue(pageOf(40, "第一页"));
      await goTo(1);
      await flushPromises();
      const calls = listSavedLayouts.mock.calls.length;
      reload.resolve(pageOf(40));
      await flushPromises();
      expect(activePage()).toBe("1");
      expect(listSavedLayouts).toHaveBeenCalledTimes(calls);
    });

    it("moves to the last page with data when the current page was emptied elsewhere", async () => {
      const { goTo, activePage } = await mountList();
      await goTo(3);
      await flushPromises();
      listSavedLayouts.mockImplementation(async ({ start }: { start: number }) =>
        start >= 40 ? pageOf(40) : pageOf(40, "剩余"));
      returnToPage();
      await flushPromises();
      expect(activePage()).toBe("2");
    });

    it("keeps the list when the fallback of a background refresh fails", async () => {
      const { wrapper, goTo, activePage } = await mountList();
      await goTo(3);
      await flushPromises();
      listSavedLayouts.mockResolvedValueOnce(pageOf(40)).mockRejectedValue(new Error("offline"));
      returnToPage();
      await flushPromises();
      expect(wrapper.text()).toContain("初始");
      expect(wrapper.text()).not.toContain("offline");
      expect(activePage()).toBe("3");
    });

    it("refreshes again when returning before the previous refresh finished", async () => {
      const { wrapper } = await mountList();
      const first = deferred();
      listSavedLayouts.mockReturnValueOnce(first.promise);
      returnToPage();
      listSavedLayouts.mockResolvedValue(pageOf(1, "保存后"));
      returnToPage();
      await flushPromises();
      first.resolve(pageOf(1, "保存前"));
      await flushPromises();
      expect(wrapper.text()).toContain("保存后");
    });

    it("drops a refresh superseded by a delete", async () => {
      const { wrapper, remove } = await mountList();
      const refresh = deferred();
      listSavedLayouts.mockReturnValueOnce(refresh.promise);
      returnToPage();
      listSavedLayouts.mockResolvedValue(pageOf(0));
      await remove();
      await flushPromises();
      refresh.resolve(pageOf(1, "已删除"));
      await flushPromises();
      expect(wrapper.findAll(".plan-thumb-button")).toHaveLength(0);
    });

    it("returning during a foreground load still ends loading and reports failure", async () => {
      const { wrapper, goTo } = await mountList();
      const slow = deferred();
      listSavedLayouts.mockReturnValueOnce(slow.promise).mockRejectedValueOnce(new Error("offline"));
      await goTo(2);
      returnToPage();
      await flushPromises();
      slow.resolve(pageOf(41, "旧结果"));
      await flushPromises();
      expect(wrapper.text()).toContain("offline");
      expect(wrapper.find(".filter-bar .is-loading").exists()).toBe(false);
      expect(wrapper.text()).not.toContain("旧结果");
    });
  });
});
