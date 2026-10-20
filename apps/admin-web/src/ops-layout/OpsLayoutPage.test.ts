import ElementPlus from "element-plus";
import { flushPromises, mount } from "@vue/test-utils";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { ApiClientError } from "../api/client";
import OpsLayoutPage from "./OpsLayoutPage.vue";

const { searchFloorPlans, openLayout, saveLayout } = vi.hoisted(() => ({
  searchFloorPlans: vi.fn(),
  openLayout: vi.fn(),
  saveLayout: vi.fn(),
}));

vi.mock("./client", () => ({
  searchFloorPlans,
  openLayout,
  saveLayout,
}));

const plan = {
  plan_id: "plan-1",
  city: "上海",
  community_name: "示例小区",
  name: "两室一厅",
  area_square_meters: 89,
  room_summary: "2室1厅",
  source: "kujiale",
};

function fakeDraft(version: number | null = 2) {
  const document = {
    schemaVersion: 1 as const,
    catalogVersion: "1",
    generatorVersion: "1",
    name: "两室一厅",
    source: { kujialePlanId: "plan-1", structureSnapshotId: "snap-1" },
    nodes: {},
    walls: {},
    openings: {},
    structuralElements: {},
    rooms: {},
    furniture: {
      bed: {
        categoryId: "bed",
        presetId: "bed-1",
        x: 1000,
        y: 1000,
        rotation: 0,
        width: 1500,
        depth: 2000,
        height: 900,
        locked: false,
        origin: "auto" as const,
      },
    },
    measurements: {},
  };
  return {
    document,
    importIssues: [] as string[],
    version,
    seedDisposition: "absent" as const,
    structureSnapshotId: "snap-1",
    furnitureAt: vi.fn(),
    roomAt: vi.fn(),
    categories: () => [{ id: "bed", label: "床" }],
    move: vi.fn(),
    rotate: vi.fn(),
    remove: vi.fn(),
    seed: () => ({ schemaVersion: 1 as const, catalogVersion: "1", generatorVersion: "1", furniture: {} }),
    commitPreview: () => ({
      seed: { schemaVersion: 1 as const, catalogVersion: "1", generatorVersion: "1", furniture: {} },
      preview: document,
    }),
    acknowledge: vi.fn(),
  };
}

describe("OpsLayoutPage", () => {
  beforeEach(() => {
    searchFloorPlans.mockReset();
    openLayout.mockReset();
    saveLayout.mockReset();
  });

  it("searches, shows a loading state while the snapshot opens, then saves", async () => {
    searchFloorPlans.mockResolvedValue({ total: 1, start: 0, num: 20, items: [plan] });
    let resolveOpen: (draft: ReturnType<typeof fakeDraft>) => void = () => {};
    openLayout.mockReturnValue(new Promise((resolve) => {
      resolveOpen = resolve;
    }));
    saveLayout.mockResolvedValue(undefined);
    const wrapper = mount(OpsLayoutPage, { global: { plugins: [ElementPlus] } });
    const searchButton = () => wrapper.findAll("button").find((button) => button.text() === "搜索户型")!;

    await searchButton().trigger("click");
    expect(searchFloorPlans).not.toHaveBeenCalled();
    expect(wrapper.text()).toContain("请填写城市或关键词");

    await wrapper.get("input").setValue("上海");
    await searchButton().trigger("click");
    await flushPromises();
    expect(searchFloorPlans).toHaveBeenCalledWith({ city: "上海", keyword: undefined, start: 0, num: 20 });
    expect(wrapper.text()).toContain("示例小区");

    const openButton = wrapper.findAll("button").find((button) => button.text() === "打开");
    await openButton!.trigger("click");
    expect(wrapper.text()).toContain("正在读取户型结构");

    resolveOpen(fakeDraft());
    await flushPromises();
    expect(wrapper.text()).toContain("还没有运营布局");
    expect(wrapper.find(".plan-furniture").exists()).toBe(true);

    const saveButton = wrapper.findAll("button").find((button) => button.text() === "保存布局");
    await saveButton!.trigger("click");
    await flushPromises();
    expect(saveLayout).toHaveBeenCalledTimes(1);
    expect(wrapper.text()).toContain("布局已保存");
  });

  it("reopens the plan when save conflicts", async () => {
    searchFloorPlans.mockResolvedValue({ total: 1, start: 0, num: 20, items: [plan] });
    openLayout.mockResolvedValue(fakeDraft());
    saveLayout.mockRejectedValue(new ApiClientError("conflict", 409));
    const wrapper = mount(OpsLayoutPage, { global: { plugins: [ElementPlus] } });

    await wrapper.get("input").setValue("上海");
    await wrapper.findAll("button").find((button) => button.text() === "搜索户型")!.trigger("click");
    await flushPromises();
    await wrapper.findAll("button").find((button) => button.text() === "打开")!.trigger("click");
    await flushPromises();
    await wrapper.findAll("button").find((button) => button.text() === "保存布局")!.trigger("click");
    await flushPromises();

    expect(saveLayout).toHaveBeenCalledTimes(1);
    expect(openLayout).toHaveBeenCalledTimes(2);
    expect(wrapper.text()).toContain("这份布局刚被别人保存，已重新打开服务器上的版本。");
  });
});
