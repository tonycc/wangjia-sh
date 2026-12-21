import ElementPlus, { ElMessageBox } from "element-plus";
import { flushPromises, mount } from "@vue/test-utils";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { components } from "../../../../packages/api-client/src/generated/schema";
import { importStructure } from "@tonycc/plan-editor";
import { clearPlanSession, putPlanSession } from "./handoff";
import OpsPlanEditPage from "./OpsPlanEditPage.vue";
import type { PlanScene3DData } from "./planScene3d";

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

  it("renders all 63 catalog entries and supports group filtering and keyword search", async () => {
    const wrapper = mount(OpsPlanEditPage, { global: { plugins: [ElementPlus] } });
    await flushPromises();

    // 原有 35 个品类、新增 12 个品类与 16 个款式
    expect(wrapper.findAll(".catalog-card")).toHaveLength(63);

    await wrapper.findAll(".group-pill").find((btn) => btn.text() === "书房")!.trigger("click");
    expect(wrapper.findAll(".catalog-card").map((el) => el.attributes("data-category"))).toEqual([
      "style:office-chair",
      "desk",
      "style:long-desk",
      "bookshelf",
      "style:bookshelf-large",
    ]);

    await wrapper.findAll(".group-pill").find((btn) => btn.text() === "全部")!.trigger("click");
    const searchInput = wrapper.find(".catalog-search input");
    await searchInput.setValue("床头柜");
    expect(wrapper.findAll(".catalog-card").map((el) => el.attributes("data-category"))).toEqual([
      "nightstand",
    ]);

    clearPlanSession(sessionKey);
    wrapper.unmount();
  });

  it("places furniture via canvas click, rejects outside clicks, and exits placing on Esc", async () => {
    const wrapper = mount(OpsPlanEditPage, { global: { plugins: [ElementPlus] } });
    await flushPromises();
    attachIdentityCtm(wrapper);

    const initialCount = wrapper.findAll(".plan-furniture").length;
    expect(initialCount).toBeGreaterThan(0);

    // 点击卡片进入待放态，按 Esc 可退出
    await wrapper.find('.catalog-card[data-category="nightstand"]').trigger("click");
    expect(wrapper.find('[data-testid="placing-banner"]').exists()).toBe(true);
    window.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape" }));
    await flushPromises();
    expect(wrapper.find('[data-testid="placing-banner"]').exists()).toBe(false);

    // 再次进入待放态
    await wrapper.find('.catalog-card[data-category="nightstand"]').trigger("click");
    expect(wrapper.find('[data-testid="placing-banner"]').text()).toContain("待放置：床头柜");

    const svgEl = wrapper.find(".plan-canvas").element;
    // 鼠标移动显示跟随虚影
    dispatchPointer(svgEl, "pointermove", 2500, 2500);
    await flushPromises();
    expect(wrapper.find(".placement-ghost").exists()).toBe(true);

    // 点击房间外区域：不新增并提示错误
    dispatchPointer(svgEl, "pointerdown", -500, -500, 0);
    await flushPromises();
    expect(wrapper.findAll(".plan-furniture")).toHaveLength(initialCount);
    expect(wrapper.text()).toContain("请点击房间内部区域放置家具");
    expect(wrapper.find('[data-testid="placing-banner"]').exists()).toBe(true);

    // 点击房间内区域：成功添加、退出待放态并自动切到「已选家具」Tab
    dispatchPointer(svgEl, "pointerdown", 2500, 2500, 0);
    await flushPromises();
    expect(wrapper.findAll(".plan-furniture")).toHaveLength(initialCount + 1);
    expect(wrapper.find('[data-testid="placing-banner"]').exists()).toBe(false);
    expect(wrapper.find('[data-tab="selected"]').classes()).toContain("active");
    expect(wrapper.find(".selected-name").text()).toBe("床头柜");
    expect(wrapper.text()).toContain("手动添加");

    wrapper.unmount();
  });

  it("supports preset size switching, scaling, rotating, duplicating, and removing selected furniture", async () => {
    const wrapper = mount(OpsPlanEditPage, { global: { plugins: [ElementPlus] } });
    await flushPromises();
    attachIdentityCtm(wrapper);

    const svgEl = wrapper.find(".plan-canvas").element;
    await wrapper.find('.catalog-card[data-category="desk"]').trigger("click");
    dispatchPointer(svgEl, "pointerdown", 3000, 3000, 0);
    await flushPromises();

    expect(wrapper.find(".selected-name").text()).toBe("书桌");
    expect(wrapper.find(".selected-size").text()).toBe("1400 × 600 mm");

    // 切换标准尺码
    await wrapper.findAll(".size-chip").find((btn) => btn.text() === "1000×600")!.trigger("click");
    expect(wrapper.find(".selected-size").text()).toBe("1000 × 600 mm");

    // 放大
    await wrapper.findAll("button").find((btn) => btn.text() === "放大 (+10%)")!.trigger("click");
    expect(wrapper.find(".selected-size").text()).toBe("1100 × 660 mm");

    // 旋转 90°
    await wrapper.findAll("button").find((btn) => btn.text() === "旋转 90°")!.trigger("click");

    // 复制一件
    const beforeDup = wrapper.findAll(".plan-furniture").length;
    await wrapper.findAll("button").find((btn) => btn.text() === "复制一件")!.trigger("click");
    expect(wrapper.findAll(".plan-furniture")).toHaveLength(beforeDup + 1);

    // 删除选中家具后回到「添加家具」Tab
    await wrapper.findAll("button").find((btn) => btn.text() === "删除")!.trigger("click");
    expect(wrapper.findAll(".plan-furniture")).toHaveLength(beforeDup);
    expect(wrapper.find('[data-tab="add"]').classes()).toContain("active");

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

  it("mounts wall decor on the wall with width, height and elevation controls, and blocks saving until it is valid", async () => {
    currentRouteQuery = { handoff: makeSessionKey(furnishedSeed()) };
    const wrapper = mount(OpsPlanEditPage, { global: { plugins: [ElementPlus] } });
    await flushPromises();
    attachIdentityCtm(wrapper);

    await wrapper.findAll(".group-pill").find((btn) => btn.text() === "墙面装饰")!.trigger("click");
    expect(wrapper.findAll(".catalog-card").map((el) => el.attributes("data-category"))).toEqual([
      "wall-art",
      "wall-mirror",
      "wall-tv",
      "style:tv-55",
      "wall-shelf",
      "wall-lamp",
      "wall-air-conditioner",
    ]);

    const svgEl = wrapper.find(".plan-canvas").element;
    await wrapper.find('.catalog-card[data-category="wall-art"]').trigger("click");
    // 虚影直接显示贴墙后的位置；远离墙面时提示无效
    dispatchPointer(svgEl, "pointermove", 3000, 250);
    await flushPromises();
    expect(wrapper.find(".placement-ghost").attributes("transform")).toBe("translate(3000 120) rotate(0)");
    expect(wrapper.find(".placement-ghost-box").classes()).toContain("valid");
    dispatchPointer(svgEl, "pointermove", 3000, 3000);
    await flushPromises();
    expect(wrapper.find(".placement-ghost-box").classes()).toContain("invalid");

    dispatchPointer(svgEl, "pointerdown", 3000, 250, 0);
    await flushPromises();
    expect(wrapper.find(".selected-name").text()).toBe("装饰画");
    expect(wrapper.find('[data-testid="rotate-handle"]').exists()).toBe(false);
    expect(wrapper.find('[data-testid="rotation-input"]').exists()).toBe(false);
    expect(wrapper.findAll(".scale-handle").map((el) => el.attributes("data-testid"))).toEqual([
      "edge-scale-handle-w",
      "edge-scale-handle-e",
    ]);
    // 墙饰画在最上层，点击区域明显厚于实际厚度
    const items = wrapper.findAll(".plan-furniture");
    const item = items[items.length - 1];
    expect(Number(item.find('[data-testid="wall-item-touch"]').attributes("height"))).toBeGreaterThan(40);
    expect(item.find(".plan-furniture-hit").attributes("height")).toBe("40");

    const input = (id: string) =>
      wrapper.findAllComponents({ name: "ElInputNumber" }).find((el) => el.attributes("data-testid") === id)!;
    const resetButton = () => wrapper.find('[data-testid="reset-elevation-btn"]');
    expect(input("wall-item-elevation-input").props("modelValue")).toBe(1300);
    expect(resetButton().attributes("disabled")).toBeDefined();
    input("wall-item-width-input").vm.$emit("update:modelValue", 1200);
    input("wall-item-height-input").vm.$emit("update:modelValue", 800);
    input("wall-item-elevation-input").vm.$emit("update:modelValue", 2500);
    await flushPromises();
    expect(wrapper.find(".selected-size").text()).toBe("1200 × 40 mm");
    expect(wrapper.find('[data-testid="selected-wall-issue"]').text()).toBe("超出墙面");
    expect(wrapper.find('[data-testid="wall-issue-badge"]').text()).toBe("1 件墙饰待调整");

    const saveBtn = wrapper.findAll("button").find((btn) => btn.text() === "保存布局")!;
    await saveBtn.trigger("click");
    await flushPromises();
    expect(saveLayout).not.toHaveBeenCalled();
    expect(wrapper.text()).toContain("有 1 件墙饰需要调整，已选中第一件：超出墙面。");

    await resetButton().trigger("click");
    expect(wrapper.find('[data-testid="wall-issue-badge"]').exists()).toBe(false);
    await saveBtn.trigger("click");
    await flushPromises();
    expect(saveLayout).toHaveBeenCalledTimes(1);
    const saved = Object.values(saveLayout.mock.calls[0][0].seed().furniture as Record<string, { categoryId: string }>);
    expect(saved.find((f) => f.categoryId === "wall-art")).toMatchObject({
      x: 3000,
      y: 120,
      width: 1200,
      depth: 40,
      height: 800,
      elevation: 1300,
    });
    wrapper.unmount();
  });

  it("stretches custom wall decor images and drags one edge with the other fixed", async () => {
    currentRouteQuery = { handoff: makeSessionKey(furnishedSeed()) };
    fetchPublishedPlanFurnitureCatalog.mockResolvedValueOnce({
      items: [
        {
          id: "pf-art",
          preset_id: "wall-art-1",
          source_kind: "builtin",
          name: "装饰画",
          semantic_category: "wall-art",
          space_group: "墙面装饰",
          width_mm: 900,
          depth_mm: 40,
          height_mm: 600,
          resize_mode: "proportional",
          image_url: "https://assets.test/art.webp",
        },
      ],
      url_expires_in_seconds: 900,
    });
    const wrapper = mount(OpsPlanEditPage, { global: { plugins: [ElementPlus] } });
    await flushPromises();
    attachIdentityCtm(wrapper);
    const svgEl = wrapper.find(".plan-canvas").element;
    await wrapper.find('.catalog-card[data-category="wall-art"]').trigger("click");
    dispatchPointer(svgEl, "pointerdown", 3000, 250, 0);
    await flushPromises();

    dispatchPointer(wrapper.find('[data-testid="edge-scale-handle-e"]').element, "pointerdown", 3450, 120, 0);
    dispatchPointer(svgEl, "pointermove", 3850, 120);
    dispatchPointer(svgEl, "pointerup", 3850, 120);
    await flushPromises();
    expect(wrapper.find(".selected-size").text()).toBe("1300 × 40 mm");
    const image = wrapper.find('[data-testid="custom-furniture-image"]');
    expect(image.attributes("width")).toBe("1300");
    expect(image.attributes("preserveAspectRatio")).toBe("none");
    expect(wrapper.find(".selected-panel").text()).not.toContain("等比例");
    const art = wrapper.findAll(".plan-furniture").find((el) => el.find("image").exists())!;
    expect(art.attributes("transform")).toBe("translate(3200 120) rotate(0)");
    wrapper.unmount();
  });

  it("supports arbitrary-angle rotation via canvas handle drag and panel input", async () => {
    const wrapper = mount(OpsPlanEditPage, { global: { plugins: [ElementPlus] } });
    await flushPromises();
    attachIdentityCtm(wrapper);

    const svgEl = wrapper.find(".plan-canvas").element;
    await wrapper.find('.catalog-card[data-category="desk"]').trigger("click");
    dispatchPointer(svgEl, "pointerdown", 3000, 3000, 0);
    await flushPromises();

    // 选中家具后出现带旋转图标的手柄
    const rotateHandle = wrapper.find('[data-testid="rotate-handle"]');
    expect(rotateHandle.exists()).toBe(true);
    expect(rotateHandle.find("circle.rotate-handle-bg").exists()).toBe(true);
    expect(rotateHandle.findAll('[data-testid="rotate-handle-icon"] path')).toHaveLength(2);
    expect(rotateHandle.find("title").text()).toContain("旋转");
    expect(wrapper.find('[data-testid="rotate-badge"]').exists()).toBe(false);

    // 从正上方 (3000, 3520) 拖到左上方 (2480, 3520)，绕中心 (3000, 3000) 旋转 +45°
    dispatchPointer(rotateHandle.element, "pointerdown", 3000, 3520, 0);
    await flushPromises();
    expect(wrapper.find('[data-testid="rotate-badge"]').text()).toBe("0°");

    dispatchPointer(svgEl, "pointermove", 2480, 3520, 0);
    await flushPromises();
    expect(wrapper.find('[data-testid="rotate-badge"]').text()).toBe("45°");
    expect(wrapper.find(".plan-furniture.selected").attributes("transform")).toContain("rotate(45)");

    // 松手后角度气泡消失
    dispatchPointer(svgEl, "pointerup", 2480, 3520, 0);
    await flushPromises();
    expect(wrapper.find('[data-testid="rotate-badge"]').exists()).toBe(false);

    // 侧栏角度输入框同步显示 45，并支持输入任意角度 137°
    const rotationInput = wrapper.find('[data-testid="rotation-input"] input');
    expect((rotationInput.element as HTMLInputElement).value).toBe("45");
    await rotationInput.setValue("137");
    await rotationInput.trigger("change");
    await flushPromises();
    expect(wrapper.find(".plan-furniture.selected").attributes("transform")).toContain("rotate(137)");

    // 保存布局时提交的草稿保留 137° 任意角度
    await wrapper.findAll("button").find((btn) => btn.text() === "保存布局")!.trigger("click");
    await flushPromises();
    expect(saveLayout).toHaveBeenCalledTimes(1);
    const savedDraft = saveLayout.mock.calls[0][0];
    const savedDesk = Object.values(savedDraft.document.furniture).find(
      (item: unknown) => (item as { categoryId: string; rotation: number }).categoryId === "desk",
    ) as { rotation: number } | undefined;
    expect(savedDesk?.rotation).toBe(137);

    wrapper.unmount();
  });

  it("renders only add/selected tabs, highlights clicked rooms on canvas, and persists room renames via label click or floor double-click", async () => {
    const wrapper = mount(OpsPlanEditPage, { global: { plugins: [ElementPlus] } });
    await flushPromises();
    attachIdentityCtm(wrapper);

    // 右侧仅保留「添加家具」和「已选家具」两个 Tab，不再渲染「空间」Tab
    expect(wrapper.find('[data-tab="rooms"]').exists()).toBe(false);
    expect(wrapper.findAll('[role="tab"]').map((el) => el.text())).toEqual(["添加家具", "已选家具"]);

    const labels = wrapper.findAll(".room-label");
    const leftRoomId = labels.find((el) => el.find(".room-name").text() === "主卧")!.attributes("data-room-id")!;
    const rightRoomId = labels.find((el) => el.find(".room-name").text() === "次卧")!.attributes("data-room-id")!;
    const backdrop = wrapper.find(".canvas-backdrop").element;

    // 初始无高亮
    expect(wrapper.find('[data-testid="room-highlight"]').exists()).toBe(false);

    // 点击左房空白地板 (2000, 2000) 自动高亮左房轮廓与标签
    dispatchPointer(backdrop, "pointerdown", 2000, 2000, 0);
    await flushPromises();
    expect(wrapper.find('[data-testid="room-highlight"]').exists()).toBe(true);
    expect(wrapper.find(`.room-label[data-room-id="${leftRoomId}"]`).classes()).toContain("highlighted");
    expect(wrapper.find(`.room-label[data-room-id="${rightRoomId}"]`).classes()).not.toContain("highlighted");

    // 点击右房空白地板 (8000, 2000) 切换高亮至右房
    dispatchPointer(backdrop, "pointerdown", 8000, 2000, 0);
    await flushPromises();
    expect(wrapper.find('[data-testid="room-highlight"]').exists()).toBe(true);
    expect(wrapper.find(`.room-label[data-room-id="${rightRoomId}"]`).classes()).toContain("highlighted");
    expect(wrapper.find(`.room-label[data-room-id="${leftRoomId}"]`).classes()).not.toContain("highlighted");

    // 点击房间外区域 (-1000, -1000) 取消高亮
    dispatchPointer(backdrop, "pointerdown", -1000, -1000, 0);
    await flushPromises();
    expect(wrapper.find('[data-testid="room-highlight"]').exists()).toBe(false);

    // 点击左房标签：高亮左房并弹出改名弹窗，改为「书房」
    await wrapper.find(`.room-label[data-room-id="${leftRoomId}"]`).trigger("click");
    await flushPromises();
    expect(wrapper.find('[data-testid="room-highlight"]').exists()).toBe(true);
    expect(wrapper.find(`.room-label[data-room-id="${leftRoomId}"]`).classes()).toContain("highlighted");
    const firstDialog = wrapper.findComponent({ name: "ElDialog" });
    expect(firstDialog.props("modelValue")).toBe(true);
    await firstDialog.findComponent({ name: "ElSelect" }).vm.$emit("update:modelValue", "书房");
    await flushPromises();
    await firstDialog.findAll("button").find((btn) => btn.text() === "确定")!.trigger("click");
    await flushPromises();
    expect(wrapper.find(`.room-label[data-room-id="${leftRoomId}"] .room-name`).text()).toBe("书房");

    // 双击右房空白地板 (8000, 2000)：高亮右房并弹出改名弹窗，改为「客厅」
    dispatchPointer(backdrop, "dblclick", 8000, 2000, 0);
    await flushPromises();
    expect(wrapper.find(`.room-label[data-room-id="${rightRoomId}"]`).classes()).toContain("highlighted");
    const secondDialog = wrapper.findComponent({ name: "ElDialog" });
    expect(secondDialog.props("modelValue")).toBe(true);
    await secondDialog.findComponent({ name: "ElSelect" }).vm.$emit("update:modelValue", "客厅");
    await flushPromises();
    await secondDialog.findAll("button").find((btn) => btn.text() === "确定")!.trigger("click");
    await flushPromises();
    expect(wrapper.find(`.room-label[data-room-id="${rightRoomId}"] .room-name`).text()).toBe("客厅");

    // 保存布局时提交的 seed 包含 rooms 覆盖
    await wrapper.findAll("button").find((btn) => btn.text() === "保存布局")!.trigger("click");
    await flushPromises();
    expect(saveLayout).toHaveBeenCalledTimes(1);
    const savedSeed = saveLayout.mock.calls[0][0].seed();
    expect(savedSeed.rooms).toEqual({
      [leftRoomId]: { name: "书房", type: "study" },
      [rightRoomId]: { name: "客厅", type: "living" },
    });

    wrapper.unmount();
  });

  it("renders room labels above furniture and handles above labels, and clears room highlight when interacting with furniture", async () => {
    const wrapper = mount(OpsPlanEditPage, { global: { plugins: [ElementPlus] } });
    await flushPromises();
    attachIdentityCtm(wrapper);

    const svgEl = wrapper.find(".plan-canvas").element;
    const backdrop = wrapper.find(".canvas-backdrop").element;

    // 先点击左房使其高亮，再进入放置态应清除高亮
    dispatchPointer(backdrop, "pointerdown", 2000, 2000, 0);
    await flushPromises();
    expect(wrapper.find('[data-testid="room-highlight"]').exists()).toBe(true);

    // 放置并选中一件家具，校验高亮清除且 DOM 图层顺序：plan-furniture < room-label < scale-handles
    await wrapper.find('.catalog-card[data-category="desk"]').trigger("click");
    await flushPromises();
    expect(wrapper.find('[data-testid="room-highlight"]').exists()).toBe(false);

    dispatchPointer(svgEl, "pointerdown", 3000, 3000, 0);
    await flushPromises();

    const ordered = Array.from(
      svgEl.querySelectorAll(".plan-furniture, .room-label, .scale-handles"),
    );
    const lastFurnitureIdx = ordered.map((el) => el.classList.contains("plan-furniture")).lastIndexOf(true);
    const firstLabelIdx = ordered.findIndex((el) => el.classList.contains("room-label"));
    const lastLabelIdx = ordered.map((el) => el.classList.contains("room-label")).lastIndexOf(true);
    const handlesIdx = ordered.findIndex((el) => el.classList.contains("scale-handles"));
    expect(firstLabelIdx).toBeGreaterThan(lastFurnitureIdx);
    expect(handlesIdx).toBeGreaterThan(lastLabelIdx);

    wrapper.unmount();
  });

  it("renders custom 2D furniture image and shows edge handles only for free resize mode", async () => {
    fetchPublishedPlanFurnitureCatalog.mockResolvedValueOnce({
      items: [
        {
          id: "pf-free-1",
          code: "PF-FREE01",
          preset_id: "custom:PF-FREE01",
          name: "长条岩板岛台",
          semantic_category: "dining-table",
          space_group: "餐厅",
          source_kind: "custom",
          width_mm: 1800,
          depth_mm: 900,
          height_mm: 850,
          resize_mode: "free",
          design_asset_id: null,
          linked_asset_code: null,
          linked_asset_name: null,
          image_url: "https://assets.test/island.webp",
          image_content_hash: "a".repeat(64),
          image_width_px: 768,
          image_height_px: 384,
        },
      ],
      url_expires_in_seconds: 900,
    });

    const wrapper = mount(OpsPlanEditPage, { global: { plugins: [ElementPlus] } });
    await flushPromises();
    attachIdentityCtm(wrapper);

    const svgEl = wrapper.find(".plan-canvas").element;
    const customCard = wrapper.find('.catalog-card[data-category="custom:PF-FREE01"]');
    expect(customCard.exists()).toBe(true);
    await customCard.trigger("click");
    await flushPromises();

    dispatchPointer(svgEl, "pointerdown", 3000, 3000, 0);
    await flushPromises();

    expect(wrapper.find('[data-testid="custom-furniture-image"]').exists()).toBe(true);
    expect(wrapper.find('[data-testid="edge-scale-handle-e"]').exists()).toBe(true);
    expect(wrapper.find('[data-testid="edge-scale-handle-n"]').exists()).toBe(true);
    expect(wrapper.find('[data-testid="free-size-controls"]').exists()).toBe(true);

    wrapper.unmount();
  });

  it("keeps the depth of thin free-resize furniture when it is selected", async () => {
    fetchPublishedPlanFurnitureCatalog.mockResolvedValueOnce({
      items: [
        {
          id: "pf-thin-1",
          code: "PF-THIN01",
          preset_id: "custom:PF-THIN01",
          name: "超薄展示板",
          semantic_category: "storage-cabinet",
          space_group: "餐厅",
          source_kind: "custom",
          width_mm: 900,
          depth_mm: 40,
          height_mm: 850,
          resize_mode: "free",
          design_asset_id: null,
          linked_asset_code: null,
          linked_asset_name: null,
          image_url: "https://assets.test/island.webp",
          image_content_hash: "a".repeat(64),
          image_width_px: 768,
          image_height_px: 384,
        },
      ],
      url_expires_in_seconds: 900,
    });

    const wrapper = mount(OpsPlanEditPage, { global: { plugins: [ElementPlus] } });
    await flushPromises();
    attachIdentityCtm(wrapper);

    const svgEl = wrapper.find(".plan-canvas").element;
    const customCard = wrapper.find('.catalog-card[data-category="custom:PF-THIN01"]');
    expect(customCard.exists()).toBe(true);
    await customCard.trigger("click");
    await flushPromises();

    dispatchPointer(svgEl, "pointerdown", 3000, 3000, 0);
    await flushPromises();

    const value = (id: string) =>
      (wrapper.find(`[data-testid="${id}"] input`).element as HTMLInputElement).value;
    expect(value("free-width-input")).toBe("900");
    expect(value("free-depth-input")).toBe("40");

    wrapper.unmount();
  });

  it("uses database builtin items without duplicating hardcoded catalog and applies builtin free resize mode", async () => {
    fetchPublishedPlanFurnitureCatalog.mockResolvedValueOnce({
      items: [
        {
          id: "pf-builtin-desk",
          code: "BUILTIN-DESK",
          preset_id: "desk-1",
          name: "标准书桌",
          semantic_category: "desk",
          space_group: "书房",
          source_kind: "builtin",
          width_mm: 1400,
          depth_mm: 600,
          height_mm: 750,
          resize_mode: "free",
          design_asset_id: null,
          linked_asset_code: null,
          linked_asset_name: null,
          image_url: null,
          image_content_hash: null,
          image_width_px: null,
          image_height_px: null,
        },
      ],
      url_expires_in_seconds: 900,
    });

    const wrapper = mount(OpsPlanEditPage, { global: { plugins: [ElementPlus] } });
    await flushPromises();
    attachIdentityCtm(wrapper);

    // 仅展示数据库返回的已发布内置项及其款式（去重且下线项不出现）
    expect(wrapper.findAll(".catalog-card").map((el) => el.attributes("data-category"))).toEqual(["desk", "style:long-desk"]);
    const deskCard = wrapper.find('.catalog-card[data-category="desk"]');
    expect(deskCard.exists()).toBe(true);
    await deskCard.trigger("click");
    await flushPromises();

    const svgEl = wrapper.find(".plan-canvas").element;
    dispatchPointer(svgEl, "pointerdown", 3000, 3000, 0);
    await flushPromises();

    // 内置项设为自由拉伸时同样显示边手柄
    expect(wrapper.find('[data-testid="edge-scale-handle-e"]').exists()).toBe(true);

    wrapper.unmount();
  });

  it("scales a catalog style proportionally even when its builtin category is set to free resize", async () => {
    fetchPublishedPlanFurnitureCatalog.mockResolvedValueOnce({
      items: [
        {
          id: "pf-builtin-desk", code: "BUILTIN-DESK", preset_id: "desk-1", name: "书桌",
          semantic_category: "desk", space_group: "书房", source_kind: "builtin",
          width_mm: 1400, depth_mm: 600, height_mm: 750, resize_mode: "free",
          design_asset_id: null, linked_asset_code: null, linked_asset_name: null,
          image_url: null, image_content_hash: null, image_width_px: null, image_height_px: null,
        },
      ],
      url_expires_in_seconds: 900,
    });
    const wrapper = mount(OpsPlanEditPage, { global: { plugins: [ElementPlus] } });
    await flushPromises();
    attachIdentityCtm(wrapper);

    await wrapper.find('.catalog-card[data-category="style:long-desk"]').trigger("click");
    const svgEl = wrapper.find(".plan-canvas").element;
    dispatchPointer(svgEl, "pointerdown", 3000, 3000, 0);
    await flushPromises();
    expect(wrapper.find(".selected-size").text()).toBe("1600 × 700 mm");
    expect(wrapper.find('[data-testid="edge-scale-handle-e"]').exists()).toBe(false);

    // 只横向拖角点：等比缩放，宽深一起变
    dispatchPointer(wrapper.find('[data-testid="corner-scale-handle-se"]').element, "pointerdown", 3800, 3350, 0);
    dispatchPointer(svgEl, "pointermove", 3600, 3350);
    dispatchPointer(svgEl, "pointerup", 3600, 3350);
    await flushPromises();
    const [width, depth] = wrapper.find(".selected-size").text().match(/\d+/g)!.map(Number);
    expect(width).toBeLessThan(1600);
    expect(width / depth).toBeCloseTo(1600 / 700, 1);
    wrapper.unmount();
  });

  it("supports wall editing mode: draw wall, edit type/thickness, remove with confirm, undo, and save seed.structure", async () => {
    fetchPublishedPlanFurnitureCatalog.mockResolvedValue({ items: [], url_expires_in_seconds: 900 });
    const confirmSpy = vi.spyOn(ElMessageBox, "confirm").mockResolvedValue("confirm" as never);

    // 构造家具位置避开 x=3000 的会话，避免画墙压住自动家具触发“房间外家具”保存拦截
    const snapshot = twoBedroomSnapshot();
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
    currentRouteQuery = {
      handoff: putPlanSession({
        plan,
        structureSnapshotId: snapshot.id,
        snapshot,
        seed: {
          schemaVersion: 1,
          catalogVersion: "1",
          generatorVersion: "1",
          furniture: {
            "f-left": {
              categoryId: "desk",
              presetId: "desk-1",
              x: 1500,
              y: 3000,
              rotation: 0,
              width: 1000,
              depth: 600,
              height: 750,
              locked: false,
              origin: "user",
            },
            "f-right": {
              categoryId: "desk",
              presetId: "desk-1",
              x: 9000,
              y: 3000,
              rotation: 0,
              width: 1000,
              depth: 600,
              height: 750,
              locked: false,
              origin: "user",
            },
          },
        },
        version: 1,
        document: imported.document,
        importIssues: [],
        roomEdits: {},
      }),
    };

    const wrapper = mount(OpsPlanEditPage, { global: { plugins: [ElementPlus] } });
    await flushPromises();
    attachIdentityCtm(wrapper);

    expect(wrapper.findAll(".room-floor")).toHaveLength(2);

    // 切换到编辑墙体模式
    await wrapper.find('[data-mode="wall"]').trigger("click");
    expect(wrapper.find('[data-testid="wall-editor-panel"]').exists()).toBe(true);

    // 进入绘制墙体并两次点击在 x=3000 处画一道新隔断墙，拆出第 3 个房间
    await wrapper.find('[data-testid="toggle-draw-wall"]').trigger("click");
    expect(wrapper.find('[data-testid="draw-wall-banner"]').exists()).toBe(true);
    const svgEl = wrapper.find(".plan-canvas").element;
    dispatchPointer(svgEl, "pointerdown", 3000, 0, 0);
    dispatchPointer(svgEl, "pointermove", 3000, 6000);
    dispatchPointer(svgEl, "pointerdown", 3000, 6000, 0);
    await flushPromises();

    expect(wrapper.findAll(".room-floor")).toHaveLength(3);
    expect(wrapper.find('[data-testid="selected-wall-panel"]').exists()).toBe(true);

    // 退出绘制态，修改已选墙体厚度为 240mm 与类型为承重墙
    await wrapper.find('[data-testid="toggle-draw-wall"]').trigger("click");
    await wrapper.find('[data-wall-thickness="240"]').trigger("click");
    await wrapper.find('[data-wall-type="load_bearing"]').trigger("click");
    await flushPromises();

    // 删除承重墙必须触发 ElMessageBox.confirm 二次确认
    await wrapper.find('[data-testid="delete-wall-btn"]').trigger("click");
    await flushPromises();
    expect(confirmSpy).toHaveBeenCalledTimes(1);
    expect(wrapper.findAll(".room-floor")).toHaveLength(2);

    // 点击撤销恢复被删的新墙（回到 3 个房间）
    await wrapper.find('[data-testid="undo-wall-btn"]').trigger("click");
    await flushPromises();
    expect(wrapper.findAll(".room-floor")).toHaveLength(3);

    // 保存布局时提交的 draft.seed().structure 应携带修改后的墙体与 3 个房间
    await wrapper.findAll("button").find((btn) => btn.text() === "保存布局")!.trigger("click");
    await flushPromises();
    expect(saveLayout).toHaveBeenCalledTimes(1);
    const savedDraft = saveLayout.mock.calls[0][0];
    const seed = savedDraft.seed();
    expect(seed.structure).toBeDefined();
    expect(Object.keys(seed.structure.rooms)).toHaveLength(3);

    confirmSpy.mockRestore();
    wrapper.unmount();
  });

  it("supports dragging walls to move them (with undo and load-bearing confirm) and zooming canvas viewBox", async () => {
    fetchPublishedPlanFurnitureCatalog.mockResolvedValue({ items: [], url_expires_in_seconds: 900 });
    const confirmSpy = vi.spyOn(ElMessageBox, "confirm").mockResolvedValue("confirm" as never);

    const wrapper = mount(OpsPlanEditPage, { global: { plugins: [ElementPlus] } });
    await flushPromises();
    attachIdentityCtm(wrapper);

    // 1. 缩放控件放大、缩小与重置，以及滚轮缩放
    const svg = wrapper.find(".plan-canvas");
    const initialViewBox = svg.attributes("viewBox")!;
    expect(wrapper.find('[data-testid="zoom-reset-btn"]').text()).toBe("100%");

    await wrapper.find('[data-testid="zoom-in-btn"]').trigger("click");
    expect(wrapper.find('[data-testid="zoom-reset-btn"]').text()).toBe("125%");
    expect(svg.attributes("viewBox")).not.toBe(initialViewBox);

    await wrapper.find('[data-testid="zoom-reset-btn"]').trigger("click");
    expect(wrapper.find('[data-testid="zoom-reset-btn"]').text()).toBe("100%");
    expect(svg.attributes("viewBox")).toBe(initialViewBox);

    svg.element.dispatchEvent(
      new WheelEvent("wheel", {
        deltaY: -120,
        clientX: 200,
        clientY: 200,
        bubbles: true,
        cancelable: true,
      }),
    );
    await flushPromises();
    expect(wrapper.find('[data-testid="zoom-reset-btn"]').text()).not.toBe("100%");
    await wrapper.find('[data-testid="zoom-reset-btn"]').trigger("click");

    // 2. 切到编辑墙体模式，点击 (6000, 3000) 选中中间竖直隔断墙，再向右拖动 1000mm
    await wrapper.find('[data-mode="wall"]').trigger("click");
    const svgEl = svg.element;
    dispatchPointer(wrapper.find(".canvas-backdrop").element, "pointerdown", 6000, 3000, 0);
    await flushPromises();
    const splitPath = wrapper.find(".wall-fill.selected");
    expect(splitPath.exists()).toBe(true);
    const splitId = splitPath.attributes("data-wall-id")!;

    dispatchPointer(splitPath.element, "pointerdown", 6000, 3000, 0);
    dispatchPointer(svgEl, "pointermove", 7000, 3000);
    await flushPromises();
    expect(wrapper.find('[data-testid="wall-drag-preview"]').exists()).toBe(true);
    dispatchPointer(svgEl, "pointerup", 7000, 3000, 0);
    await flushPromises();

    // 移动后新墙出现在 x=7000 附近（6900~7100）
    expect(wrapper.find('[data-testid="wall-drag-preview"]').exists()).toBe(false);
    const movedPath = wrapper.find(`.wall-fill[data-wall-id="${splitId}"]`);
    expect(movedPath.exists()).toBe(true);
    expect(movedPath.attributes("d")).toContain("7100");
    expect(movedPath.attributes("d")).toContain("6900");

    // 3. 将该墙设为承重墙再拖动，应触发 ElMessageBox.confirm 二次确认
    await wrapper.find('[data-wall-type="load_bearing"]').trigger("click");
    await flushPromises();
    const bearingPath = wrapper.find(".wall-fill.selected");
    dispatchPointer(bearingPath.element, "pointerdown", 7000, 3000, 0);
    dispatchPointer(svgEl, "pointermove", 6500, 3000);
    dispatchPointer(svgEl, "pointerup", 6500, 3000, 0);
    await flushPromises();
    expect(confirmSpy).toHaveBeenCalledTimes(1);

    // 4. 撤销能恢复回 x=7000
    await wrapper.find('[data-testid="undo-wall-btn"]').trigger("click");
    await flushPromises();
    const restoredPath = wrapper.find(".wall-fill.selected");
    expect(restoredPath.attributes("d")).toContain("7100");
    expect(restoredPath.attributes("d")).toContain("6900");

    confirmSpy.mockRestore();
    wrapper.unmount();
  });

  it("renders full-area canvas layout and toggles side panel collapse", async () => {
    fetchPublishedPlanFurnitureCatalog.mockResolvedValue({ items: [], url_expires_in_seconds: 900 });
    const wrapper = mount(OpsPlanEditPage, { global: { plugins: [ElementPlus] } });
    await flushPromises();

    expect(wrapper.find(".plan-edit-page").exists()).toBe(true);
    expect(wrapper.find(".plan-stage .canvas-shell .plan-canvas").exists()).toBe(true);
    expect(wrapper.find(".plan-actions").exists()).toBe(true);

    const toggleBtn = wrapper.find('[data-testid="toggle-panel-btn"]');
    expect(toggleBtn.text()).toContain("收起面板");

    await toggleBtn.trigger("click");
    expect(wrapper.find(".plan-actions").exists()).toBe(false);
    expect(toggleBtn.text()).toContain("展开面板");

    await toggleBtn.trigger("click");
    expect(wrapper.find(".plan-actions").exists()).toBe(true);
    expect(toggleBtn.text()).toContain("收起面板");

    wrapper.unmount();
  });

  it("pans floorplan via left-click drag on backdrop and via toggleable pan mode", async () => {
    fetchPublishedPlanFurnitureCatalog.mockResolvedValue({ items: [], url_expires_in_seconds: 900 });
    const wrapper = mount(OpsPlanEditPage, { global: { plugins: [ElementPlus] } });
    await flushPromises();
    attachIdentityCtm(wrapper);

    const svg = wrapper.find(".plan-canvas");
    const svgEl = svg.element;
    const backdropEl = wrapper.find(".canvas-backdrop").element;
    const initialViewBox = svg.attributes("viewBox")!;

    // 单击空白处（未超过阈值）不平移
    dispatchPointer(backdropEl, "pointerdown", 100, 100, 0);
    dispatchPointer(svgEl, "pointermove", 102, 100);
    dispatchPointer(svgEl, "pointerup", 102, 100, 0);
    await flushPromises();
    expect(svg.attributes("viewBox")).toBe(initialViewBox);

    // 空白处左键拖动超过阈值 -> 平移整个户型图
    dispatchPointer(backdropEl, "pointerdown", 100, 100, 0);
    dispatchPointer(svgEl, "pointermove", 220, 180);
    dispatchPointer(svgEl, "pointerup", 220, 180, 0);
    await flushPromises();
    expect(svg.attributes("viewBox")).not.toBe(initialViewBox);

    // 重置恢复原始 viewBox
    await wrapper.find('[data-testid="zoom-reset-btn"]').trigger("click");
    expect(svg.attributes("viewBox")).toBe(initialViewBox);

    // 开启「拖动」抓手模式，按任意位置左键拖动也能平移，按 Esc 退出
    const panBtn = wrapper.find('[data-testid="pan-mode-btn"]');
    await panBtn.trigger("click");
    expect(panBtn.classes()).toContain("active");
    dispatchPointer(svgEl, "pointerdown", 300, 300, 0);
    dispatchPointer(svgEl, "pointermove", 420, 360);
    dispatchPointer(svgEl, "pointerup", 420, 360, 0);
    await flushPromises();
    expect(svg.attributes("viewBox")).not.toBe(initialViewBox);

    window.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape" }));
    await flushPromises();
    expect(panBtn.classes()).not.toContain("active");

    wrapper.unmount();
  });

  it("switches between 2D and 3D views, disables 2D-only buttons instead of hiding them, defaults to 3D asset library and replaces from it", async () => {
    fetchPublishedPlanFurnitureCatalog.mockResolvedValue({
      items: [],
      assets_3d: [
        {
          id: "asset-bed-default",
          code: "DA-BED-01",
          name: "原木双人床",
          semantic_category: "bed",
          layout_category: "bed",
          replace_category: "bed",
          space_group: "卧室",
          width_mm: 1800,
          depth_mm: 2000,
          height_mm: 950,
          model_glb_url: "https://storage.test/bed-default.glb",
          thumbnail_url: "https://storage.test/bed-default.png",
        },
        {
          id: "asset-bed-leather",
          code: "DA-BED-02",
          name: "现代真皮大床",
          semantic_category: "bed",
          layout_category: "bed",
          replace_category: "bed",
          space_group: "卧室",
          width_mm: 2100,
          depth_mm: 2200,
          height_mm: 1080,
          model_glb_url: "https://storage.test/bed-leather.glb",
          thumbnail_url: "https://storage.test/bed-leather.png",
        },
        {
          id: "asset-lamp",
          code: "asset-lamp",
          name: "落地灯",
          semantic_category: "floor_lamp",
          layout_category: null,
          replace_category: null,
          space_group: "其他",
          width_mm: 500,
          depth_mm: 500,
          height_mm: 900,
          model_glb_url: "https://storage.test/asset-lamp.glb",
          thumbnail_url: null,
        },
        {
          id: "asset-dining-chair",
          code: "asset-dining-chair",
          name: "餐椅",
          semantic_category: "dining_chair",
          layout_category: null,
          replace_category: "chair",
          space_group: "其他",
          width_mm: 500,
          depth_mm: 500,
          height_mm: 900,
          model_glb_url: "https://storage.test/asset-dining-chair.glb",
          thumbnail_url: null,
        },
      ],
      url_expires_in_seconds: 900,
    });

    const wrapper = mount(OpsPlanEditPage, { global: { plugins: [ElementPlus] } });
    await flushPromises();

    // 切换到 3D 视角
    await wrapper.find('[data-view="3d"]').trigger("click");
    await flushPromises();
    expect(wrapper.find('[data-testid="plan-scene-3d"]').exists()).toBe(true);
    expect(wrapper.find(".plan-canvas").exists()).toBe(false);

    // 3D 视角下不可操作的按钮变灰禁用，而不是消失
    const wallModeBtn = wrapper.find('[data-mode="wall"]');
    const furnitureModeBtn = wrapper.find('[data-mode="furniture"]');
    const addTabBtn = wrapper.find('[data-tab="add"]');
    expect(wallModeBtn.exists()).toBe(true);
    expect((wallModeBtn.element as HTMLButtonElement).disabled).toBe(true);
    expect(furnitureModeBtn.exists()).toBe(true);
    expect((furnitureModeBtn.element as HTMLButtonElement).disabled).toBe(false);
    expect(addTabBtn.exists()).toBe(true);
    expect((addTabBtn.element as HTMLButtonElement).disabled).toBe(false);

    const scene3d = wrapper.findComponent({ name: "PlanScene3D" });
    const sceneData = scene3d.props("sceneData") as {
      furniture: {
        id: string;
        categoryId: string;
        position: { x: number; z: number };
        rotationY: number;
        resolvedAsset3DId?: string;
        modelGlbUrl?: string;
      }[];
    };
    const bedBefore = sceneData.furniture.find((item) => item.categoryId === "bed")!;
    expect(bedBefore).toBeTruthy();
    // 默认自动命中 3D 家具库中尺寸最接近的床模型
    expect(bedBefore.resolvedAsset3DId).toBe("asset-bed-default");
    expect(bedBefore.modelGlbUrl).toBe("https://storage.test/bed-default.glb");

    // 在 3D 场景中点击选中床
    scene3d.vm.$emit("select", bedBefore.id);
    await flushPromises();
    expect(wrapper.find('[data-testid="replace-furniture-panel-3d"]').exists()).toBe(true);

    // 选中家具后可直接旋转、删除
    const rotateBtn = wrapper.findAll("button").find((btn) => btn.text() === "旋转 90°")!;
    const deleteBtn = wrapper.findAll("button").find((btn) => btn.text() === "删除")!;
    expect(rotateBtn.exists()).toBe(true);
    expect((rotateBtn.element as HTMLButtonElement).disabled).toBe(false);
    expect(deleteBtn.exists()).toBe(true);
    expect((deleteBtn.element as HTMLButtonElement).disabled).toBe(false);

    // 「全部」里不提供没有对应类别的款式；相近类别换上后归入对应类别
    await wrapper.find('[data-testid="replace-scope-all"]').trigger("click");
    expect(wrapper.find('[data-replace-3d-asset="asset-lamp"]').exists()).toBe(false);
    await wrapper.find('[data-replace-3d-asset="asset-dining-chair"]').trigger("click");
    await flushPromises();
    const asChair = (scene3d.props("sceneData") as typeof sceneData).furniture.find((item) => item.id === bedBefore.id)!;
    expect(asChair.categoryId).toBe("chair");
    expect(asChair.resolvedAsset3DId).toBe("asset-dining-chair");
    await wrapper.find('[data-testid="undo-wall-btn"]').trigger("click");
    await flushPromises();

    // 从 3D 家具库中点击更换为「现代真皮大床」
    const replaceBtn = wrapper.find('[data-replace-3d-asset="asset-bed-leather"]');
    expect(replaceBtn.exists()).toBe(true);
    await replaceBtn.trigger("click");
    await flushPromises();

    const updatedSceneData = scene3d.props("sceneData") as {
      furniture: {
        id: string;
        presetId: string;
        position: { x: number; z: number };
        rotationY: number;
        width: number;
        depth: number;
        height: number;
        resolvedAsset3DId?: string;
        modelGlbUrl?: string;
      }[];
    };
    const bedAfter = updatedSceneData.furniture.find((item) => item.id === bedBefore.id)!;
    expect(bedAfter.presetId).toBe("asset:asset-bed-leather");
    expect(bedAfter.resolvedAsset3DId).toBe("asset-bed-leather");
    // 新款更深，靠墙一侧随之让出，仍贴着内墙面（100mm）
    expect(bedAfter.position).toEqual({ ...bedBefore.position, z: -1.2 });
    expect(bedAfter.rotationY).toBeCloseTo(bedBefore.rotationY, 6);
    expect(bedAfter.width).toBeCloseTo(2.1, 4);
    expect(bedAfter.depth).toBeCloseTo(2.2, 4);
    expect(bedAfter.height).toBeCloseTo(1.08, 4);
    expect(bedAfter.modelGlbUrl).toBe("https://storage.test/bed-leather.glb");

    // 切回 2D 视角，同步展示新款式名称与尺寸，且 2D 按钮恢复可用
    await wrapper.find('[data-view="2d"]').trigger("click");
    await flushPromises();
    expect(wrapper.find(".plan-canvas").exists()).toBe(true);
    expect(wrapper.find(".selected-name").text()).toContain("现代真皮大床");
    expect(wrapper.find(".selected-size").text()).toContain("2100 × 2200");
    expect((wrapper.find('[data-mode="wall"]').element as HTMLButtonElement).disabled).toBe(false);

    // 点击撤销恢复原款式，换款提示一并消失
    expect(wrapper.find(".editor-alerts").text()).toContain("已更换为");
    await wrapper.find('[data-testid="undo-wall-btn"]').trigger("click");
    await flushPromises();
    expect(wrapper.find(".selected-size").text()).not.toContain("2100 × 2200");
    expect(wrapper.find(".editor-alerts").exists()).toBe(false);

    wrapper.unmount();
  });

  it("moves, rotates, duplicates and removes furniture in the 3D view and saves the result", async () => {
    currentRouteQuery = { handoff: makeSessionKey(furnishedSeed()) };
    const wrapper = mount(OpsPlanEditPage, { global: { plugins: [ElementPlus] } });
    await flushPromises();
    await wrapper.find('[data-view="3d"]').trigger("click");
    await flushPromises();

    const scene3d = wrapper.findComponent({ name: "PlanScene3D" });
    const nodes = () => (scene3d.props("sceneData") as PlanScene3DData).furniture;
    const button = (text: string) => wrapper.findAll("button").find((btn) => btn.text() === text)!;

    // 拖动未选中的家具：松手后移动并选中
    scene3d.vm.$emit("move", "left", { x: 2000, y: 4000 });
    await flushPromises();
    expect(scene3d.props("selectedId")).toBe("left");
    expect(nodes().find((item) => item.id === "left")!.position).toEqual({ x: 2, y: 0, z: -4 });

    await button("旋转 90°").trigger("click");
    expect(nodes().find((item) => item.id === "left")!.rotationY).toBeCloseTo(Math.PI / 2, 6);

    await button("复制一件").trigger("click");
    expect(nodes()).toHaveLength(3);

    // 删除后回到「添加家具」
    await button("删除").trigger("click");
    expect(nodes()).toHaveLength(2);
    expect(scene3d.props("selectedId")).toBeNull();
    expect(wrapper.find('[data-tab="add"]').classes()).toContain("active");

    await button("保存布局").trigger("click");
    await flushPromises();
    expect(JSON.stringify(saveLayout.mock.calls[0])).toContain('"x":2000,"y":4000,"rotation":90');

    wrapper.unmount();
  });

  it("adds furniture and moves wall decor in the 3D view", async () => {
    currentRouteQuery = { handoff: makeSessionKey(furnishedSeed()) };
    const wrapper = mount(OpsPlanEditPage, { global: { plugins: [ElementPlus] } });
    await flushPromises();
    await wrapper.find('[data-view="3d"]').trigger("click");
    await wrapper.find('[data-tab="add"]').trigger("click");

    const scene3d = wrapper.findComponent({ name: "PlanScene3D" });
    const nodes = () => (scene3d.props("sceneData") as PlanScene3DData).furniture;

    // 落地家具：点在房间外时提示并保持待放置
    await wrapper.find('.catalog-card[data-category="nightstand"]').trigger("click");
    expect(scene3d.props("placing")).toMatchObject({ isWallMounted: false });
    scene3d.vm.$emit("place", null);
    await flushPromises();
    expect(wrapper.text()).toContain("请点击房间内部区域放置家具");
    expect(wrapper.find('[data-testid="placing-banner"]').exists()).toBe(true);

    scene3d.vm.$emit("place", { x: 1500, y: 1500 });
    await flushPromises();
    expect(scene3d.props("placing")).toBeNull();
    expect(nodes()).toHaveLength(3);
    const added = nodes().find((item) => item.id === scene3d.props("selectedId"))!;
    expect(added).toMatchObject({ categoryId: "nightstand", position: { x: 1.5, y: 0, z: -1.5 } });

    // 墙饰：贴到所点的墙并使用所点的高度
    await wrapper.find('[data-tab="add"]').trigger("click");
    await wrapper.find('.catalog-card[data-category="wall-art"]').trigger("click");
    expect(scene3d.props("placing")).toMatchObject({ isWallMounted: true });
    const wallMountAt = scene3d.props("wallMountAt") as (
      point: { x: number; y: number },
      size: { width: number; depth: number },
    ) => { x: number; y: number; rotation: number } | null;
    const size = scene3d.props("placing") as { width: number; depth: number };
    expect(wallMountAt({ x: 3000, y: 3000 }, size)).toBeNull();
    scene3d.vm.$emit("place", wallMountAt({ x: 3000, y: 5850 }, size), 1230);
    await flushPromises();
    const artId = scene3d.props("selectedId") as string;
    const art = () => nodes().find((item) => item.id === artId)!;
    expect(art()).toMatchObject({ isWallMounted: true, position: { x: 3, y: 1.23 } });

    // 拖到另一面墙并改变高度
    const target = wallMountAt({ x: 150, y: 2000 }, size)!;
    scene3d.vm.$emit("move", artId, target, 1500);
    await flushPromises();
    expect(art().position).toEqual({ x: target.x / 1000, y: 1.5, z: -target.y / 1000 });
    expect(art().rotationY).toBeCloseTo((target.rotation * Math.PI) / 180, 6);
    expect(target.rotation).toBe(270);

    // Esc 退出待放置
    await wrapper.find('[data-tab="add"]').trigger("click");
    await wrapper.find('.catalog-card[data-category="desk"]').trigger("click");
    window.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape" }));
    await flushPromises();
    expect(scene3d.props("placing")).toBeNull();

    wrapper.unmount();
  });

  it("keeps floor furniture out of walls in 2D and 3D and reports when it does not fit", async () => {
    currentRouteQuery = { handoff: makeSessionKey(furnishedSeed()) };
    const wrapper = mount(OpsPlanEditPage, { global: { plugins: [ElementPlus] } });
    await flushPromises();
    await wrapper.find('[data-view="3d"]').trigger("click");
    const scene3d = wrapper.findComponent({ name: "PlanScene3D" });
    type Point = { x: number; y: number };
    const moveTarget = scene3d.props("moveTarget") as (id: string, point: Point) => Point | null;
    const placeAt = scene3d.props("placeAt") as (point: Point) => Point | null;
    const nodes = () => (scene3d.props("sceneData") as PlanScene3DData).furniture;
    const { id, width, depth } = nodes().find((item) => !item.isWallMounted)!;

    const target = moveTarget(id, { x: -5000, y: 3000 })!;
    expect(target.x).toBeGreaterThan(Math.min(width, depth) * 500);
    expect(moveTarget(id, target)).toEqual(target);
    scene3d.vm.$emit("move", id, { x: -5000, y: 3000 });
    await flushPromises();
    expect(nodes().find((item) => item.id === id)!.position.x).toBeCloseTo(target.x / 1000, 6);

    await wrapper.find('[data-tab="add"]').trigger("click");
    await wrapper.find('.catalog-card[data-category="nightstand"]').trigger("click");
    expect(placeAt({ x: -500, y: 3000 })).toBeNull();
    const spot = placeAt({ x: 110, y: 3000 })!;
    expect(spot.x).toBeGreaterThan(300);
    scene3d.vm.$emit("place", { x: 110, y: 3000 });
    await flushPromises();
    const added = nodes().find((item) => item.id === scene3d.props("selectedId"))!;
    expect(added.position.x).toBeCloseTo(spot.x / 1000, 6);

    wrapper.unmount();
  });

  it("keeps editing disabled in 3D for curtains generated from windows", async () => {
    const snapshot = twoBedroomSnapshot();
    snapshot.openings = [
      { id: "win", tp: "window", hostIds: ["outline0"], location: { p0: { x: 2250, y: 0 }, p1: { x: 3750, y: 0 } }, width: 1500 },
    ];
    currentRouteQuery = { handoff: makeSessionKey(furnishedSeed(), snapshot) };
    const wrapper = mount(OpsPlanEditPage, { global: { plugins: [ElementPlus] } });
    await flushPromises();
    await wrapper.find('[data-view="3d"]').trigger("click");
    await flushPromises();

    const scene3d = wrapper.findComponent({ name: "PlanScene3D" });
    const curtain = (scene3d.props("sceneData") as PlanScene3DData).furniture.find((item) => item.isVirtualWindowCurtain)!;
    expect(curtain).toBeTruthy();
    scene3d.vm.$emit("select", curtain.id);
    await flushPromises();
    for (const text of ["放大 (+10%)", "旋转 90°", "复制一件", "删除"]) {
      const button = wrapper.findAll("button").find((btn) => btn.text() === text)!;
      expect((button.element as HTMLButtonElement).disabled).toBe(true);
    }

    wrapper.unmount();
  });

  it("changes a room's wall material from the 3D view and keeps it after saving", async () => {
    sessionKey = makeSessionKey(furnishedSeed());
    currentRouteQuery = { handoff: sessionKey };
    const wrapper = mount(OpsPlanEditPage, { global: { plugins: [ElementPlus] } });
    await flushPromises();
    await wrapper.find('[data-view="3d"]').trigger("click");
    await flushPromises();
    expect(wrapper.find(".selected-label").text()).toBe("点选家具或墙面进行编辑");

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
});
