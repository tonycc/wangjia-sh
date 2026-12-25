import { flushPromises, mount } from "@vue/test-utils";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { createMemoryHistory, createRouter } from "vue-router";
import { api, type Community, type FloorPlan } from "../api/client";
import { clearCatalogCache, getOpeningPreview, setOpeningPreview } from "../editor/preload";
import FindPage from "./FindPage.vue";

const city = { id: 1, name: "深圳市" };
const community = (name: string) => ({ community_id: name, name, city_id: 1, city_name: "深圳市", region_name: "南山区" }) as unknown as Community;

async function open() {
  const router = createRouter({ history: createMemoryHistory(), routes: [{ path: "/", component: FindPage }] });
  const wrapper = mount(FindPage, { global: { plugins: [router] } });
  await flushPromises();
  return { wrapper, input: wrapper.find("#community") };
}
const wait = async () => {
  await vi.advanceTimersByTimeAsync(400);
  await flushPromises();
};

beforeEach(() => {
  localStorage.clear();
  clearCatalogCache();
  setOpeningPreview(null);
  vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] });
  vi.spyOn(api, "areas").mockResolvedValue({ provinces: [{ id: 1, name: "广东省", cities: [city] }] } as unknown as Awaited<ReturnType<typeof api.areas>>);
  vi.spyOn(api, "searchCommunities").mockImplementation(async (_area, keyword) => [community(`${keyword}花园`)]);
  vi.spyOn(api, "searchFloorPlans").mockResolvedValue({ items: [], total: 0 } as unknown as Awaited<ReturnType<typeof api.searchFloorPlans>>);
});
afterEach(() => {
  vi.useRealTimers();
  vi.restoreAllMocks();
});

it("does not open the previous community when Enter follows a new keyword at once", async () => {
  localStorage.setItem("plan-web:city", JSON.stringify(city));
  const { wrapper, input } = await open();
  await input.setValue("阳光");
  await wait();
  await input.setValue("万科");
  await input.trigger("keydown", { key: "Enter" });
  expect(api.searchFloorPlans).not.toHaveBeenCalled();
  await wait();
  await input.trigger("keydown", { key: "Enter" });
  expect(wrapper.find("h1").text()).toBe("万科花园");
  wrapper.unmount();
});

it("keeps a community typed before the city was chosen, and searches it", async () => {
  const { wrapper, input } = await open();
  await input.setValue("阳光");
  await wait();
  expect(api.searchCommunities).not.toHaveBeenCalled();
  await wrapper.find(".cities .chip").trigger("click");
  await flushPromises();
  expect((input.element as HTMLInputElement).value).toBe("阳光");
  expect(wrapper.find(".option").text()).toContain("阳光花园");
  wrapper.unmount();
});

it("filters floor plans by both room type and area, and resets both when switching community", async () => {
  localStorage.setItem("plan-web:city", JSON.stringify(city));
  const { wrapper, input } = await open();
  await input.setValue("阳光");
  await wait();
  await wrapper.find(".option").trigger("click");
  await flushPromises();

  expect(api.searchFloorPlans).toHaveBeenLastCalledWith(expect.objectContaining({
    community_id: "阳光花园",
    spec_type: null,
    area_type: null,
  }));

  const chips = wrapper.findAll(".filter-panel .chip");
  const room3 = chips.find((chip) => chip.text() === "3室");
  const area100 = chips.find((chip) => chip.text() === "100-120m²");
  expect(room3).toBeTruthy();
  expect(area100).toBeTruthy();

  await room3!.trigger("click");
  await flushPromises();
  expect(api.searchFloorPlans).toHaveBeenLastCalledWith(expect.objectContaining({
    spec_type: 3,
    area_type: null,
  }));

  await area100!.trigger("click");
  await flushPromises();
  expect(api.searchFloorPlans).toHaveBeenLastCalledWith(expect.objectContaining({
    spec_type: 3,
    area_type: 4,
  }));

  // 切换小区时重置房型与面积筛选。
  await input.setValue("万科");
  await wait();
  await wrapper.find(".option").trigger("click");
  await flushPromises();
  expect(api.searchFloorPlans).toHaveBeenLastCalledWith(expect.objectContaining({
    community_id: "万科花园",
    spec_type: null,
    area_type: null,
  }));
  wrapper.unmount();
});

it("prefetches catalog on preview modal and stores opening preview on arrange", async () => {
  localStorage.setItem("plan-web:city", JSON.stringify(city));
  const plan = {
    plan_id: "fp-1",
    community_name: "阳光花园",
    name: "A2",
    room_summary: "3室2厅",
    area_square_meters: 89,
    thumbnail_url: "https://example.com/a2.png",
  } as unknown as FloorPlan;
  vi.mocked(api.searchFloorPlans).mockResolvedValue({ items: [plan], total: 1 } as unknown as Awaited<ReturnType<typeof api.searchFloorPlans>>);
  vi.spyOn(api, "listPlans").mockResolvedValue({ items: [], total: 0 } as unknown as Awaited<ReturnType<typeof api.listPlans>>);
  vi.spyOn(api, "furnitureCatalog").mockResolvedValue({ items: [], assets_3d: [], url_expires_in_seconds: 600 });

  const router = createRouter({
    history: createMemoryHistory(),
    routes: [
      { path: "/", component: FindPage },
      { path: "/new/:floorPlanId", component: { template: "<p>editor</p>" } },
    ],
  });
  const wrapper = mount(FindPage, { global: { plugins: [router] } });
  await flushPromises();

  await wrapper.find("#community").setValue("阳光");
  await wait();
  await wrapper.find(".option").trigger("click");
  await flushPromises();

  await wrapper.find(".card").trigger("click");
  await flushPromises();
  expect(api.furnitureCatalog).toHaveBeenCalledTimes(1);

  await wrapper.find(".actions .btn.primary").trigger("click");
  await flushPromises();
  expect(getOpeningPreview("fp-1")).toEqual({
    floorPlanId: "fp-1",
    name: "阳光花园 A2",
    spec: "3室2厅 · 89㎡",
    thumbnailUrl: "https://example.com/a2.png",
  });
  expect(router.currentRoute.value.path).toBe("/new/fp-1");
  wrapper.unmount();
});
