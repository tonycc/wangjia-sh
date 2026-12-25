import { flushPromises, mount } from "@vue/test-utils";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { createMemoryHistory, createRouter, RouterView } from "vue-router";
import { PlanEditor } from "@tonycc/plan-editor-vue";
import { ApiError, api, type FurnitureCatalog, type ImportedFloorPlan, type PlanDocument, type UserPlan } from "../api/client";
import { clearCatalogCache, setOpeningPreview } from "../editor/preload";
import { dialog, toast } from "../feedback";
import { SPECS, toSnapshot } from "../home/samplePlans";
import { relogin, signedIn } from "../session";
import EditorPage from "./EditorPage.vue";

const imported = {
  floor_plan: { source_plan_id: "fp", city: "深圳", community_name: "阳光花园", name: "A2 户型", area_square_meters: 89, room_summary: "3室2厅" },
  structure_snapshot: toSnapshot("snap", SPECS.one),
} as unknown as ImportedFloorPlan;

/** 模拟服务端保存的方案。 */
let stored: Map<string, { version: number; document: PlanDocument }>;

async function open(path: string) {
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [
      { path: "/plans", component: { template: "<p>我的方案</p>" } },
      { path: "/find", component: { template: "<p>找户型</p>" } },
      { path: "/new/:floorPlanId", component: EditorPage, props: true },
      { path: "/plans/:id", component: EditorPage, props: true },
    ],
  });
  await router.push(path);
  const wrapper = mount(RouterView, { global: { plugins: [router] } });
  await flushPromises();
  const editor = () => wrapper.findComponent(PlanEditor);
  return {
    router,
    wrapper,
    editor,
    state: () => wrapper.find(".state").text(),
    rename: async (name: string) => {
      editor().props("draft").rename(name);
      editor().vm.$emit("change");
      await flushPromises();
    },
    save: async () => {
      editor().vm.$emit("save");
      await flushPromises();
    },
  };
}
const choose = async (value: string | null) => {
  dialog.value!.resolve(value);
  await flushPromises();
};
const names = () => [...stored.values()].map(({ document }) => document.name);

beforeEach(() => {
  stored = new Map();
  toast.value = null;
  clearCatalogCache();
  setOpeningPreview(null);
  signedIn({ id: "u", phone: "138****8000" });
  vi.spyOn(api, "furnitureCatalog").mockRejectedValue(new ApiError(503, "BUSY", "忙"));
  vi.spyOn(api, "importFloorPlan").mockResolvedValue(imported);
  vi.spyOn(api, "layoutSeed").mockResolvedValue(null);
  vi.spyOn(api, "getPlan").mockImplementation(async (id) => {
    const plan = stored.get(id);
    if (!plan) throw new ApiError(404, "PLAN_NOT_FOUND", "方案不存在");
    return { id, ...structuredClone(plan) } as unknown as UserPlan;
  });
  vi.spyOn(api, "savePlan").mockImplementation(async (id, document, expected) => {
    const plan = stored.get(id);
    if (!plan && expected !== null) throw new ApiError(404, "PLAN_NOT_FOUND", "方案不存在");
    if (plan && plan.version !== expected) throw new ApiError(409, "PLAN_VERSION_CONFLICT", "已在别处保存");
    const version = (plan?.version ?? 0) + 1;
    stored.set(id, { version, document: JSON.parse(JSON.stringify(document)) });
    return { version } as Awaited<ReturnType<typeof api.savePlan>>;
  });
});
afterEach(() => {
  dialog.value = null;
  vi.restoreAllMocks();
});

describe("EditorPage", () => {
  it("opens a floor plan without the furniture catalog and keeps the editor after the first save", async () => {
    const page = await open("/new/fp");
    const { draft } = page.editor().props();
    expect(draft.document.name).toBe("阳光花园 A2 户型");
    expect(page.state()).toBe("未保存");
    await page.save();
    const [id] = stored.keys();
    expect(page.router.currentRoute.value.path).toBe(`/plans/${id}`);
    expect(page.state()).toBe("已保存");
    expect(page.editor().props("draft")).toBe(draft);
    expect(api.getPlan).not.toHaveBeenCalled();
    await page.rename("第二版");
    await page.save();
    expect([...stored.values()].map(({ version }) => version)).toEqual([2]);
    page.wrapper.unmount();
  });

  it("leaves an untouched new plan without asking", async () => {
    const page = await open("/new/fp");
    await page.router.push("/plans");
    expect(dialog.value).toBeNull();
    expect(page.router.currentRoute.value.path).toBe("/plans");
    page.wrapper.unmount();
  });

  it("asks before leaving with changes, and really leaves after saving", async () => {
    const page = await open("/new/fp");
    await page.rename("改过");
    void page.router.push("/plans");
    await flushPromises();
    await choose(null);
    expect(page.router.currentRoute.value.path).toBe("/new/fp");
    void page.router.push("/plans");
    await flushPromises();
    await choose("save");
    expect(page.router.currentRoute.value.path).toBe("/plans");
    expect(names()).toEqual(["改过"]);
    page.wrapper.unmount();
  });

  it("saves a copy or loads the latest version after a conflict", async () => {
    const page = await open("/new/fp");
    await page.save();
    const [id] = stored.keys();
    const elsewhere = () => {
      const plan = stored.get(id)!;
      stored.set(id, { version: plan.version + 1, document: { ...plan.document, name: "别处" } });
    };
    elsewhere();
    await page.rename("我的");
    await page.save();
    await choose("copy");
    expect(names()).toEqual(["别处", "我的 副本"]);
    expect(page.router.currentRoute.value.path).not.toBe(`/plans/${id}`);

    await page.router.push(`/plans/${id}`);
    await flushPromises();
    elsewhere();
    await page.rename("又改");
    await page.save();
    await choose("latest");
    expect(page.editor().props("draft").document.name).toBe("别处");
    expect(page.state()).toBe("已保存");
    page.wrapper.unmount();
  });

  it("offers to save a copy when the account does not have the plan", async () => {
    const page = await open("/new/fp");
    await page.save();
    stored.clear();
    await page.rename("换号后");
    await page.save();
    expect(dialog.value!.choices.map(({ value }) => value)).toEqual(["copy", "switch"]);
    await choose("copy");
    expect(names()).toEqual(["换号后"]);
    expect(page.state()).toBe("已保存");
    page.wrapper.unmount();
  });

  it("explains why a plan cannot be opened", async () => {
    const page = await open("/plans/gone");
    expect(page.wrapper.text()).toContain("方案不存在");
    expect(page.wrapper.findAll("button").map((button) => button.text())).toEqual(["返回"]);
    page.wrapper.unmount();
  });

  it("does not come back to the editor when the first save finishes after leaving", async () => {
    const page = await open("/new/fp");
    let finish = () => {};
    const real = vi.mocked(api.savePlan).getMockImplementation()!;
    vi.mocked(api.savePlan).mockImplementationOnce(async (...args) => {
      await new Promise<void>((resolve) => { finish = resolve; });
      return real(...args);
    });
    await page.rename("改过");
    await page.save();
    void page.router.push("/plans");
    await flushPromises();
    expect(dialog.value).toBeNull();
    finish();
    await flushPromises();
    expect(page.router.currentRoute.value.path).toBe("/plans");
    expect(names()).toEqual(["改过"]);
    page.wrapper.unmount();
  });

  it("fetches the furniture catalog again after logging in", async () => {
    const expired = new ApiError(401, "SESSION_EXPIRED", "");
    const catalog = { items: [], assets_3d: [], url_expires_in_seconds: 600 };
    vi.mocked(api.furnitureCatalog).mockRejectedValueOnce(expired).mockResolvedValueOnce(catalog);
    vi.mocked(api.importFloorPlan).mockRejectedValueOnce(expired);
    const page = await open("/new/fp");
    relogin.value!.done(true);
    await flushPromises();
    expect(page.editor().props("catalog")).toEqual(catalog);
    page.wrapper.unmount();
  });

  it("renders the editor without waiting for the furniture catalog, then updates it when ready", async () => {
    let resolveCatalog!: (value: FurnitureCatalog) => void;
    const catalog: FurnitureCatalog = { items: [], assets_3d: [], url_expires_in_seconds: 600 };
    vi.mocked(api.furnitureCatalog).mockImplementationOnce(() => new Promise((resolve) => { resolveCatalog = resolve; }));

    const page = await open("/new/fp");
    expect(page.editor().exists()).toBe(true);
    resolveCatalog(catalog);
    await flushPromises();
    expect(page.editor().props("catalog")).toEqual(catalog);
    page.wrapper.unmount();
  });

  it("shows the editor skeleton and floor plan preview while importing", async () => {
    let resolveImport!: (value: ImportedFloorPlan) => void;
    vi.mocked(api.importFloorPlan).mockImplementationOnce(() => new Promise((resolve) => { resolveImport = resolve; }));
    setOpeningPreview({ floorPlanId: "fp", name: "阳光花园 A2 户型", spec: "3室2厅 · 89㎡", thumbnailUrl: "https://example.com/fp.png" });

    const page = await open("/new/fp");
    expect(page.wrapper.find(".editor-skeleton").exists()).toBe(true);
    expect(page.wrapper.text()).toContain("阳光花园 A2 户型");
    expect(page.wrapper.text()).toContain("正在获取户型结构");

    resolveImport(imported);
    await flushPromises();
    expect(page.editor().exists()).toBe(true);
    page.wrapper.unmount();
  });
});
