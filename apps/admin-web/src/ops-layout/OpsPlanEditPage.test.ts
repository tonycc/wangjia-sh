import ElementPlus from "element-plus";
import { flushPromises, mount } from "@vue/test-utils";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { components } from "../../../../packages/api-client/src/generated/schema";
import { toRaw } from "vue";
import { importStructure, type LayoutDraft } from "@tonycc/plan-editor";
import { ApiClientError } from "../api/client";
import { putPlanSession } from "./handoff";
import OpsPlanEditPage from "./OpsPlanEditPage.vue";
import type { PlanScene3DData } from "../../../../packages/plan-editor-vue/src/planScene3d";

type StructureSnapshot = components["schemas"]["StructureSnapshot"];

const { preparePlanSession, saveLayout, routerReplace, fetchPublishedPlanFurnitureCatalog } = vi.hoisted(() => ({
  preparePlanSession: vi.fn(),
  saveLayout: vi.fn(),
  routerReplace: vi.fn(),
  fetchPublishedPlanFurnitureCatalog: vi.fn().mockResolvedValue({ items: [], url_expires_in_seconds: 900 }),
}));

let currentRouteQuery: Record<string, string> = {};

vi.mock("vue-router", () => ({
  useRoute: () => ({ query: currentRouteQuery }),
  useRouter: () => ({ replace: routerReplace }),
}));

vi.mock("./client", async (importOriginal) => {
  const actual = await importOriginal<typeof import("./client")>();
  return {
    ...actual,
    preparePlanSession,
    saveLayout,
  };
});

vi.mock("../api/planFurniture", () => ({
  fetchPublishedPlanFurnitureCatalog,
}));

function loop(points: number[][]) {
  return {
    curves: points.map(([x, y], index) => ({
      p0: { x, y },
      p1: {
        x: points[(index + 1) % points.length][0],
        y: points[(index + 1) % points.length][1],
      },
    })),
  };
}

function walls(points: number[][], prefix: string) {
  return loop(points).curves.map((location, index) => ({
    id: `${prefix}${index}`,
    location,
    thickness: 200,
  }));
}

function twoBedroomSnapshot(): StructureSnapshot {
  return {
    id: "00000000-0000-4000-8000-000000000001",
    floor_plan_snapshot_id: "00000000-0000-4000-8000-000000000002",
    rooms: [
      {
        id: "left",
        roomName: "主卧",
        roomType: "bedroom",
        roomContour: loop([[100, 100], [5900, 100], [5900, 5900], [100, 5900]]),
      },
      {
        id: "right",
        roomName: "次卧",
        roomType: "bedroom",
        roomContour: loop([[6100, 100], [11900, 100], [11900, 5900], [6100, 5900]]),
      },
    ],
    walls: [
      ...walls([[0, 0], [12000, 0], [12000, 6000], [0, 6000]], "outline"),
      { id: "split", location: { p0: { x: 6000, y: 0 }, p1: { x: 6000, y: 6000 } }, thickness: 200 },
    ],
    openings: [],
    element_mesh_summary: [],
  };
}

type PlanLayoutSeed = components["schemas"]["PlanLayoutSeed"];

/** 两间卧室都已有家具的方案：打开时不会自动补墙饰。 */
function furnishedSeed(): PlanLayoutSeed {
  const desk = (x: number) => ({
    categoryId: "desk", presetId: "desk-1", x, y: 3000, rotation: 0, width: 1200, depth: 600, height: 750, origin: "user" as const, locked: false,
  });
  return { schemaVersion: 1, catalogVersion: "1", generatorVersion: "1", furniture: { left: desk(3000), right: desk(9000) } };
}

function makeSessionKey(seed: PlanLayoutSeed | null = null, snapshot = twoBedroomSnapshot()) {
  const plan = {
    plan_id: "plan-1",
    city: "上海",
    community_name: "阳光花园",
    name: "两室一厅",
    area_square_meters: 89,
    room_summary: "2室1厅",
    source: "kujiale",
  };
  const imported = importStructure(snapshot, plan.plan_id, plan.name);
  imported.document.furniture = {};
  return putPlanSession({
    plan,
    structureSnapshotId: snapshot.id,
    snapshot,
    seed,
    version: seed ? 1 : null,
    document: imported.document,
    importIssues: [],
    roomEdits: {},
  });
}

function attachIdentityCtm(wrapper: ReturnType<typeof mount>) {
  const svg = wrapper.find(".plan-canvas").element;
  const g = svg.querySelector("g") as SVGElement & { getScreenCTM?: () => unknown };
  const identity = {
    a: 1,
    b: 0,
    c: 0,
    d: 1,
    e: 0,
    f: 0,
    inverse: () => identity,
  };
  g.getScreenCTM = () => identity;
}

function dispatchPointer(el: Element, type: string, clientX: number, clientY: number, button = 0) {
  const event = new MouseEvent(type, {
    bubbles: true,
    cancelable: true,
    clientX,
    clientY,
    button,
  });
  el.dispatchEvent(event);
}

describe("OpsPlanEditPage", () => {
  let sessionKey = "";

  beforeEach(() => {
    sessionStorage.clear();
    sessionKey = makeSessionKey();
    currentRouteQuery = { handoff: sessionKey };
    preparePlanSession.mockReset();
    saveLayout.mockReset().mockResolvedValue(undefined);
    routerReplace.mockReset();
  });

  it("loads the furniture catalog without waiting for the plan", async () => {
    currentRouteQuery = { plan: encodeURIComponent(JSON.stringify({ plan_id: "p" })) };
    preparePlanSession.mockReturnValue(new Promise(() => {}));
    fetchPublishedPlanFurnitureCatalog.mockClear();
    const wrapper = mount(OpsPlanEditPage, { global: { plugins: [ElementPlus] } });
    await flushPromises();

    expect(preparePlanSession).toHaveBeenCalledTimes(1);
    expect(fetchPublishedPlanFurnitureCatalog).toHaveBeenCalledTimes(1);
    wrapper.unmount();
  });

  it("blocks saving when any furniture is outside rooms and allows saving once moved back inside", async () => {
    const wrapper = mount(OpsPlanEditPage, { global: { plugins: [ElementPlus] } });
    await flushPromises();
    attachIdentityCtm(wrapper);

    const svgEl = wrapper.find(".plan-canvas").element;
    await wrapper.find('.catalog-card[data-category="nightstand"]').trigger("click");
    dispatchPointer(svgEl, "pointerdown", 3000, 3000, 0);
    await flushPromises();

    // 将刚添加的家具拖到房间外
    const furnitureEls = wrapper.findAll(".plan-furniture");
    const lastFurniture = furnitureEls[furnitureEls.length - 1].element;
    dispatchPointer(lastFurniture, "pointerdown", 3000, 3000, 0);
    dispatchPointer(svgEl, "pointermove", -1000, -1000, 0);
    dispatchPointer(svgEl, "pointerup", -1000, -1000, 0);
    await flushPromises();

    expect(wrapper.text()).toContain("1 件在房间外");
    expect(wrapper.findAll(".outside-badge")).toHaveLength(1);

    // 点击保存布局被阻断
    await wrapper.findAll("button").find((btn) => btn.text() === "保存布局")!.trigger("click");
    await flushPromises();
    expect(saveLayout).not.toHaveBeenCalled();
    expect(wrapper.text()).toContain("有 1 件家具落在房间外，请拖回房间内后再保存");

    // 拖回房间内
    const outsideEl = wrapper.findAll(".plan-furniture")[furnitureEls.length - 1].element;
    dispatchPointer(outsideEl, "pointerdown", -1000, -1000, 0);
    dispatchPointer(svgEl, "pointermove", 3000, 3000, 0);
    dispatchPointer(svgEl, "pointerup", 3000, 3000, 0);
    await flushPromises();

    expect(wrapper.findAll(".outside-badge")).toHaveLength(0);

    // 再次保存成功
    await wrapper.findAll("button").find((btn) => btn.text() === "保存布局")!.trigger("click");
    await flushPromises();
    expect(saveLayout).toHaveBeenCalledTimes(1);

    wrapper.unmount();
  });

  it("opens new plans with automatic wall decor that can be saved as is", async () => {
    const wrapper = mount(OpsPlanEditPage, { global: { plugins: [ElementPlus] } });
    await flushPromises();
    expect(wrapper.findAll('[data-testid="wall-item-touch"]')).toHaveLength(2);
    expect(wrapper.find('[data-testid="wall-issue-badge"]').exists()).toBe(false);
    await wrapper.findAll("button").find((btn) => btn.text() === "保存布局")!.trigger("click");
    await flushPromises();
    expect(saveLayout).toHaveBeenCalledTimes(1);
    wrapper.unmount();
  });

  it("changes a room's wall material from the 3D view and keeps it after saving", async () => {
    sessionKey = makeSessionKey(furnishedSeed());
    currentRouteQuery = { handoff: sessionKey };
    const wrapper = mount(OpsPlanEditPage, { global: { plugins: [ElementPlus] } });
    await flushPromises();
    await wrapper.find('[data-view="3d"]').trigger("click");
    await vi.dynamicImportSettled();
    await flushPromises();
    expect(wrapper.find('[data-testid="selected-panel"]').exists()).toBe(false);

    const scene3d = wrapper.findComponent({ name: "PlanScene3D" });
    const materials = () => Object.fromEntries(
      (scene3d.props("sceneData") as PlanScene3DData).wallFaces.map((face) => [face.roomId, face.materialId]),
    );
    const active = () => wrapper.findAll('[data-testid="wall-material-panel"] .active').map((el) => el.text());
    const [left, right] = Object.keys(materials());
    expect(materials()).toEqual({ [left]: null, [right]: null });

    // 先选家具再选墙面，两者不同时选中
    scene3d.vm.$emit("select", "left");
    await flushPromises();
    scene3d.vm.$emit("selectWall", left);
    await flushPromises();
    expect(scene3d.props("selectedId")).toBeNull();
    expect(scene3d.props("selectedWallRoomId")).toBe(left);
    expect(wrapper.find('[data-testid="replace-furniture-panel-3d"]').exists()).toBe(false);
    expect(wrapper.find(".selected-name").text()).toBe("主卧");
    expect(wrapper.find("[data-wall-material]").text()).toBe("默认");
    expect(active()).toEqual(["默认"]);

    await wrapper.find('[data-wall-material="wall-wood-1"]').trigger("click");
    expect(active()).toEqual(["木饰面"]);
    expect(materials()).toEqual({ [left]: "wall-wood-1", [right]: null });

    // 点家具或切回 2D 时取消选中墙面
    scene3d.vm.$emit("select", "right");
    await flushPromises();
    expect(scene3d.props("selectedWallRoomId")).toBeNull();
    scene3d.vm.$emit("selectWall", left);
    await flushPromises();
    await wrapper.find('[data-view="2d"]').trigger("click");
    await flushPromises();
    expect(wrapper.find('[data-testid="wall-material-panel"]').exists()).toBe(false);

    // 走真实保存流程，再用写回的会话重新打开
    const { saveLayout: realSave } = await vi.importActual<typeof import("./client")>("./client");
    const fetchMock = vi.spyOn(globalThis, "fetch").mockImplementation(async () => new Response(
      JSON.stringify({ version: 2 }), { status: 200, headers: { "content-type": "application/json" } },
    ));
    saveLayout.mockImplementation(realSave);
    await wrapper.findAll("button").find((btn) => btn.text() === "保存布局")!.trigger("click");
    await flushPromises();
    expect(wrapper.text()).toContain("布局已保存。");
    expect(String(fetchMock.mock.calls[0][1]?.body)).toContain('"wallMaterialId":"wall-wood-1"');
    fetchMock.mockRestore();
    wrapper.unmount();

    const reopened = mount(OpsPlanEditPage, { global: { plugins: [ElementPlus] } });
    await flushPromises();
    await reopened.find('[data-view="3d"]').trigger("click");
    await vi.dynamicImportSettled();
    await flushPromises();
    const reopenedScene = reopened.findComponent({ name: "PlanScene3D" });
    const faces = (reopenedScene.props("sceneData") as PlanScene3DData).wallFaces;
    expect(new Set(faces.filter((face) => face.roomId === left).map((face) => face.materialId))).toEqual(new Set(["wall-wood-1"]));
    reopened.unmount();
  });

  it("locks editing until saving finishes or fails", async () => {
    sessionKey = makeSessionKey(furnishedSeed());
    currentRouteQuery = { handoff: sessionKey };
    const wrapper = mount(OpsPlanEditPage, { global: { plugins: [ElementPlus] } });
    await flushPromises();
    await wrapper.find('[data-mode="wall"]').trigger("click");
    attachIdentityCtm(wrapper);
    const wallIds = () => wrapper.findAll("[data-wall-id]").map((el) => el.attributes("data-wall-id"));
    const before = wallIds();
    // 选中没有门窗的隔断墙
    for (const id of before) {
      dispatchPointer(wrapper.find(`[data-wall-id="${id}"]`).element, "pointerdown", 0, 0);
      await flushPromises();
      if (wrapper.find('[data-testid="selected-wall-panel"] .selected-name').text() !== "承重墙") break;
    }
    const pressDelete = async () => {
      window.dispatchEvent(new KeyboardEvent("keydown", { key: "Delete" }));
      await flushPromises();
    };
    const editor = wrapper.find(".plan-editor");
    expect(editor.attributes("inert")).toBeUndefined();

    let failSave!: (error: Error) => void;
    saveLayout.mockImplementation(() => new Promise((_, reject) => { failSave = reject; }));
    await wrapper.findAll("button").find((btn) => btn.text() === "保存布局")!.trigger("click");
    expect(editor.attributes("inert")).toBeDefined();
    await pressDelete();
    expect(wallIds()).toEqual(before);

    failSave(new Error("网络异常"));
    await flushPromises();
    expect(editor.attributes("inert")).toBeUndefined();
    await pressDelete();
    expect(wallIds().length).toBeLessThan(before.length);
    wrapper.unmount();
  });

  it("shows what the server returned after saving, and reports conflicts", async () => {
    currentRouteQuery = { handoff: makeSessionKey(furnishedSeed()) };
    const wrapper = mount(OpsPlanEditPage, { global: { plugins: [ElementPlus] } });
    await flushPromises();
    const saveButton = () => wrapper.findAll("button").find((btn) => btn.text() === "保存布局")!;
    const transforms = () => wrapper.findAll(".plan-furniture").map((el) => el.attributes("transform")).join();

    // 服务端把左边的书桌放到了别处
    saveLayout.mockImplementation(async (draft: LayoutDraft) => {
      const preview = structuredClone(toRaw(draft.commitPreview().preview));
      preview.furniture.left.x = 1234;
      draft.acknowledge(2, preview);
    });
    await saveButton().trigger("click");
    await flushPromises();
    expect(wrapper.text()).toContain("布局已保存。");
    expect(transforms()).toContain("1234");

    saveLayout.mockRejectedValue(new ApiClientError("conflict", 409));
    await saveButton().trigger("click");
    await flushPromises();
    expect(wrapper.text()).toContain("这份布局刚被别人保存，请关闭后从列表重新打开。");
    expect(wrapper.text()).not.toContain("布局已保存。");
    wrapper.unmount();
  });

  it("reloads the furniture catalog when the editor asks and keeps the current one on failure", async () => {
    const wrapper = mount(OpsPlanEditPage, { global: { plugins: [ElementPlus] } });
    await flushPromises();
    const editor = wrapper.findComponent({ name: "PlanEditor" });
    const next = { items: [], assets_3d: [], url_expires_in_seconds: 600 };
    fetchPublishedPlanFurnitureCatalog.mockResolvedValueOnce(next);
    editor.vm.$emit("refreshCatalog");
    await flushPromises();
    expect(editor.props("catalog")).toEqual(next);

    fetchPublishedPlanFurnitureCatalog.mockRejectedValueOnce(new Error("网络异常"));
    editor.vm.$emit("refreshCatalog");
    await flushPromises();
    expect(editor.props("catalog")).toEqual(next);
    wrapper.unmount();
  });

  it("reports when the plan cannot be opened", async () => {
    currentRouteQuery = {};
    const wrapper = mount(OpsPlanEditPage, { global: { plugins: [ElementPlus] } });
    await flushPromises();
    expect(wrapper.text()).toContain("缺少户型会话，请从列表重新打开。");
    expect(wrapper.findComponent({ name: "PlanEditor" }).exists()).toBe(false);
    wrapper.unmount();
  });
});
