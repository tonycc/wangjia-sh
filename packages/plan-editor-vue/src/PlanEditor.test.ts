import ElementPlus, { ElMessageBox } from "element-plus";
import { flushPromises, mount } from "@vue/test-utils";
import { describe, expect, it, vi } from "vitest";
import type { components } from "@tonycc/api-client";
import { createLayoutDraft } from "@tonycc/plan-editor";
import PlanEditor from "./PlanEditor.vue";
import type { PlanScene3DData } from "./planScene3d";
import type { PlanFurnitureCatalogResponse } from "./types";

type StructureSnapshot = components["schemas"]["StructureSnapshot"];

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

const freeDeskCatalog: PlanFurnitureCatalogResponse = {
  items: [
    {
      id: "pf-builtin-desk", code: "BUILTIN-DESK", preset_id: "desk-1", name: "书桌",
      semantic_category: "desk", space_group: "书房", source_kind: "builtin",
      width_mm: 1200, depth_mm: 600, height_mm: 750, resize_mode: "free",
      design_asset_id: null, linked_asset_code: null, linked_asset_name: null,
      image_url: null, image_content_hash: null, image_width_px: null, image_height_px: null,
    },
  ],
  url_expires_in_seconds: 900,
};

function mountEditor(options: {
  seed?: PlanLayoutSeed;
  snapshot?: StructureSnapshot;
  catalog?: PlanFurnitureCatalogResponse;
  props?: Partial<InstanceType<typeof PlanEditor>["$props"]>;
} = {}) {
  const snapshot = options.snapshot ?? twoBedroomSnapshot();
  const draft = createLayoutDraft({
    snapshot,
    planId: "plan-1",
    name: "两室一厅",
    saved: options.seed ?? null,
    version: options.seed ? 1 : null,
    structureSnapshotId: snapshot.id,
    roomEdits: {},
  });
  const wrapper = mount(PlanEditor, {
    props: {
      draft,
      catalog: options.catalog ?? { items: [], assets_3d: [], url_expires_in_seconds: 900 },
      blockInvalidSave: true,
      ...options.props,
    },
    global: { plugins: [ElementPlus] },
  });
  return { wrapper, draft };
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

/** 只输入、不提交；setValue 会同时触发 change。 */
async function typeInto(el: HTMLInputElement, text: string) {
  el.value = text;
  el.dispatchEvent(new Event("input", { bubbles: true }));
  await flushPromises();
}

describe("PlanEditor", () => {
  it("renders all 63 catalog entries and supports group filtering and keyword search", async () => {
    const { wrapper } = mountEditor()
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

    wrapper.unmount();
  });

  it("places furniture via canvas click, rejects outside clicks, and exits placing on Esc", async () => {
    const { wrapper } = mountEditor()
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

    // 点击房间内区域：成功添加、退出待放态并在右侧显示「已选家具」操作面板
    dispatchPointer(svgEl, "pointerdown", 2500, 2500, 0);
    await flushPromises();
    expect(wrapper.findAll(".plan-furniture")).toHaveLength(initialCount + 1);
    expect(wrapper.find('[data-testid="placing-banner"]').exists()).toBe(false);
    expect(wrapper.find('[data-testid="selected-panel"]').exists()).toBe(true);
    expect(wrapper.find(".selected-name").text()).toBe("床头柜");
    expect(wrapper.text()).toContain("手动添加");

    wrapper.unmount();
  });

  it("supports preset size switching, scaling, rotating, duplicating, and removing selected furniture", async () => {
    const { wrapper } = mountEditor()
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

    // 删除选中家具后右侧操作面板自动收起，左侧添加家具面板保持可见
    await wrapper.findAll("button").find((btn) => btn.text() === "删除")!.trigger("click");
    expect(wrapper.findAll(".plan-furniture")).toHaveLength(beforeDup);
    expect(wrapper.find('[data-testid="selected-panel"]').exists()).toBe(false);
    expect(wrapper.find('[data-testid="catalog-panel"]').exists()).toBe(true);

    wrapper.unmount();
  });

  it("mounts wall decor on the wall with width, height and elevation controls, and blocks saving until it is valid", async () => {
    const { wrapper, draft } = mountEditor({ seed: furnishedSeed() })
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
    expect(wrapper.emitted("save")).toBeUndefined();
    expect(wrapper.text()).toContain("有 1 件墙饰需要调整，已选中第一件：超出墙面。");

    await resetButton().trigger("click");
    expect(wrapper.find('[data-testid="wall-issue-badge"]').exists()).toBe(false);
    await saveBtn.trigger("click");
    await flushPromises();
    expect(wrapper.emitted("save")).toHaveLength(1);
    const saved = Object.values(draft.seed().furniture as Record<string, { categoryId: string }>);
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
    const catalog: PlanFurnitureCatalogResponse = {
      items: [
        {
          id: "pf-art",
          code: "pf-art",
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
    };
    const { wrapper } = mountEditor({ seed: furnishedSeed(), catalog })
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

  it("拖动缩放手柄时靠墙的一侧不动，另一侧跟着指针", async () => {
    const seed = furnishedSeed();
    Object.assign(seed.furniture.left, { x: 700, y: 3000 });
    const { wrapper, draft } = mountEditor({ seed });
    await flushPromises();
    attachIdentityCtm(wrapper);
    const svgEl = wrapper.find(".plan-canvas").element;
    const drag = async (handle: string, from: [number, number], to: [number, number]) => {
      dispatchPointer(wrapper.find(`[data-testid="${handle}"]`).element, "pointerdown", ...from, 0);
      dispatchPointer(svgEl, "pointermove", ...to);
      dispatchPointer(svgEl, "pointerup", ...to);
      await flushPromises();
    };
    dispatchPointer(wrapper.findAll(".plan-furniture")[0].element, "pointerdown", 700, 3000, 0);
    dispatchPointer(svgEl, "pointerup", 700, 3000);
    await flushPromises();

    // 等比缩放：左侧靠墙，右下角跟着指针
    await drag("corner-scale-handle-se", [1300, 3300], [1900, 3450]);
    expect(draft.document.furniture.left).toMatchObject({ x: 1000, y: 3000, width: 1800, depth: 900 });

    // 抓靠墙的角往家具中心拖，应缩小而不是放大
    await drag("corner-scale-handle-sw", [100, 3450], [700, 3225]);
    expect(draft.document.furniture.left).toMatchObject({ x: 550, y: 3000, width: 900, depth: 450 });
    wrapper.unmount();
  });

  it("自由拉伸时，靠墙方向按指针位移改变尺寸，其余方向两侧同时伸缩", async () => {
    const seed = furnishedSeed();
    Object.assign(seed.furniture.left, { x: 700, y: 3000 });
    const { wrapper, draft } = mountEditor({ seed, catalog: freeDeskCatalog });
    await flushPromises();
    attachIdentityCtm(wrapper);
    const svgEl = wrapper.find(".plan-canvas").element;
    dispatchPointer(wrapper.findAll(".plan-furniture")[0].element, "pointerdown", 700, 3000, 0);
    dispatchPointer(svgEl, "pointerup", 700, 3000);
    await flushPromises();
    dispatchPointer(wrapper.find('[data-testid="corner-scale-handle-se"]').element, "pointerdown", 1300, 3300, 0);
    dispatchPointer(svgEl, "pointermove", 1500, 3400);
    dispatchPointer(svgEl, "pointerup", 1500, 3400);
    await flushPromises();
    expect(draft.document.furniture.left).toMatchObject({ x: 800, y: 3000, width: 1400, depth: 800 });
    wrapper.unmount();
  });

  it("supports arbitrary-angle rotation via canvas handle drag and panel input", async () => {
    const { wrapper, draft } = mountEditor()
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
    expect(wrapper.emitted("save")).toHaveLength(1);
    const savedDesk = Object.values(draft.document.furniture).find(
      (item: unknown) => (item as { categoryId: string; rotation: number }).categoryId === "desk",
    ) as { rotation: number } | undefined;
    expect(savedDesk?.rotation).toBe(137);

    wrapper.unmount();
  });

  it("renders only add/selected tabs, highlights clicked rooms on canvas, and persists room renames via label click or floor double-click", async () => {
    const { wrapper, draft } = mountEditor()
    await flushPromises();
    attachIdentityCtm(wrapper);

    // 桌面端左侧常驻「添加家具」面板，右侧仅在选中家具后显示，不再渲染「空间」Tab
    expect(wrapper.find('[data-tab="rooms"]').exists()).toBe(false);
    expect(wrapper.find('[data-testid="catalog-panel"]').exists()).toBe(true);
    expect(wrapper.find('[data-testid="selected-panel"]').exists()).toBe(false);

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
    expect(wrapper.emitted("save")).toHaveLength(1);
    const savedSeed = draft.seed();
    expect(savedSeed.rooms).toEqual({
      [leftRoomId]: { name: "书房", type: "study" },
      [rightRoomId]: { name: "客厅", type: "living" },
    });

    wrapper.unmount();
  });

  it("renders room labels above furniture and handles above labels, and clears room highlight when interacting with furniture", async () => {
    const { wrapper } = mountEditor()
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
    const catalog: PlanFurnitureCatalogResponse = {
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
    };

    const { wrapper } = mountEditor({ catalog })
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
    const catalog: PlanFurnitureCatalogResponse = {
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
    };

    const { wrapper } = mountEditor({ catalog })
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
    const catalog: PlanFurnitureCatalogResponse = {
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
    };

    const { wrapper } = mountEditor({ catalog })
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
    const catalog: PlanFurnitureCatalogResponse = {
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
    };
    const { wrapper } = mountEditor({ catalog })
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
    const confirmSpy = vi.spyOn(ElMessageBox, "confirm").mockResolvedValue("confirm" as never);

    // 家具避开 x=3000，避免画墙压住家具触发“房间外家具”保存拦截
    const seed = furnishedSeed();
    seed.furniture["left"].x = 1500;
    const { wrapper, draft } = mountEditor({ seed })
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
    await wrapper.find('[data-testid="undo-btn"]').trigger("click");
    await flushPromises();
    expect(wrapper.findAll(".room-floor")).toHaveLength(3);

    // 保存布局时提交的 draft.seed().structure 应携带修改后的墙体与 3 个房间
    await wrapper.findAll("button").find((btn) => btn.text() === "保存布局")!.trigger("click");
    await flushPromises();
    expect(wrapper.emitted("save")).toHaveLength(1);
    const saved = draft.seed();
    expect(saved.structure).toBeDefined();
    expect(Object.keys(saved.structure!.rooms)).toHaveLength(3);

    confirmSpy.mockRestore();
    wrapper.unmount();
  });

  it("supports dragging walls to move them (with undo and load-bearing confirm) and zooming canvas viewBox", async () => {
    const confirmSpy = vi.spyOn(ElMessageBox, "confirm").mockResolvedValue("confirm" as never);

    const { wrapper } = mountEditor()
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
    await wrapper.find('[data-testid="undo-btn"]').trigger("click");
    await flushPromises();
    const restoredPath = wrapper.find(".wall-fill.selected");
    expect(restoredPath.attributes("d")).toContain("7100");
    expect(restoredPath.attributes("d")).toContain("6900");

    confirmSpy.mockRestore();
    wrapper.unmount();
  });

  it("renders full-area canvas layout and toggles side panel collapse", async () => {
    const { wrapper } = mountEditor()
    await flushPromises();

    expect(wrapper.find(".plan-stage .canvas-shell .plan-canvas").exists()).toBe(true);
    expect(wrapper.find('[data-testid="catalog-panel"]').exists()).toBe(true);
    expect(wrapper.find('[data-testid="selected-panel"]').exists()).toBe(false);

    const toggleBtn = wrapper.find('[data-testid="toggle-panel-btn"]');
    expect(toggleBtn.text()).toContain("收起面板");

    await toggleBtn.trigger("click");
    expect(wrapper.find('[data-testid="catalog-panel"]').exists()).toBe(false);
    expect(toggleBtn.text()).toContain("展开面板");

    await toggleBtn.trigger("click");
    expect(wrapper.find('[data-testid="catalog-panel"]').exists()).toBe(true);
    expect(toggleBtn.text()).toContain("收起面板");

    wrapper.unmount();
  });

  it("pans floorplan via left-click drag on backdrop and via toggleable pan mode", async () => {
    const { wrapper } = mountEditor()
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
    const catalog: PlanFurnitureCatalogResponse = {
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
    };

    const { wrapper } = mountEditor({ catalog })
    await flushPromises();

    // 切换到 3D 视角
    await wrapper.find('[data-view="3d"]').trigger("click");
    await vi.dynamicImportSettled();
    await flushPromises();
    expect(wrapper.find('[data-testid="plan-scene-3d"]').exists()).toBe(true);
    expect(wrapper.find(".plan-canvas").exists()).toBe(false);

    // 3D 视角下不可操作的按钮变灰禁用，左侧添加家具面板依然可用
    const wallModeBtn = wrapper.find('[data-mode="wall"]');
    const furnitureModeBtn = wrapper.find('[data-mode="furniture"]');
    const catalogPanel = wrapper.find('[data-testid="catalog-panel"]');
    expect(wallModeBtn.exists()).toBe(true);
    expect((wallModeBtn.element as HTMLButtonElement).disabled).toBe(true);
    expect(furnitureModeBtn.exists()).toBe(true);
    expect((furnitureModeBtn.element as HTMLButtonElement).disabled).toBe(false);
    expect(catalogPanel.exists()).toBe(true);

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

    // 在 3D 场景中点击选中床：默认在「调整家具」页签可直接旋转、删除
    scene3d.vm.$emit("select", bedBefore.id);
    await flushPromises();
    expect(wrapper.find('[data-testid="selected-tab-adjust"]').classes()).toContain("active");

    const rotateBtn = wrapper.findAll("button").find((btn) => btn.text() === "旋转 90°")!;
    const deleteBtn = wrapper.findAll("button").find((btn) => btn.text() === "删除")!;
    expect(rotateBtn.exists()).toBe(true);
    expect((rotateBtn.element as HTMLButtonElement).disabled).toBe(false);
    expect(deleteBtn.exists()).toBe(true);
    expect((deleteBtn.element as HTMLButtonElement).disabled).toBe(false);

    // 切到「替换家具」页签，展示 3D 家具库
    await wrapper.find('[data-testid="selected-tab-replace"]').trigger("click");
    await flushPromises();
    expect(wrapper.find('[data-testid="replace-furniture-panel-3d"]').exists()).toBe(true);

    // 「全部」里不提供没有对应类别的款式；相近类别换上后归入对应类别
    await wrapper.find('[data-testid="replace-scope-all"]').trigger("click");
    expect(wrapper.find('[data-replace-3d-asset="asset-lamp"]').exists()).toBe(false);
    await wrapper.find('[data-replace-3d-asset="asset-dining-chair"]').trigger("click");
    await flushPromises();
    const asChair = (scene3d.props("sceneData") as typeof sceneData).furniture.find((item) => item.id === bedBefore.id)!;
    expect(asChair.categoryId).toBe("chair");
    expect(asChair.resolvedAsset3DId).toBe("asset-dining-chair");
    await wrapper.find('[data-testid="undo-btn"]').trigger("click");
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
    await wrapper.find('[data-testid="undo-btn"]').trigger("click");
    await flushPromises();
    expect(wrapper.find(".selected-size").text()).not.toContain("2100 × 2200");
    expect(wrapper.find(".editor-alerts").exists()).toBe(false);

    wrapper.unmount();
  });

  it("moves, rotates, duplicates and removes furniture in the 3D view and saves the result", async () => {
    const { wrapper, draft } = mountEditor({ seed: furnishedSeed() })
    await flushPromises();
    await wrapper.find('[data-view="3d"]').trigger("click");
    await vi.dynamicImportSettled();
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

    // 删除后右侧操作面板收起，左侧添加家具面板保持可见
    await button("删除").trigger("click");
    expect(nodes()).toHaveLength(2);
    expect(scene3d.props("selectedId")).toBeNull();
    expect(wrapper.find('[data-testid="selected-panel"]').exists()).toBe(false);
    expect(wrapper.find('[data-testid="catalog-panel"]').exists()).toBe(true);

    await button("保存布局").trigger("click");
    await flushPromises();
    expect(JSON.stringify(draft.seed())).toContain('"x":2000,"y":4000,"rotation":90');

    wrapper.unmount();
  });

  it("adds furniture and moves wall decor in the 3D view", async () => {
    const { wrapper } = mountEditor({ seed: furnishedSeed() })
    await flushPromises();
    await wrapper.find('[data-view="3d"]').trigger("click");
    await vi.dynamicImportSettled();
    await flushPromises();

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

    // 墙饰：贴到所点的墙并使用所点的高度（左侧目录常驻，直接点击即可添加）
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
    await wrapper.find('.catalog-card[data-category="desk"]').trigger("click");
    window.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape" }));
    await flushPromises();
    expect(scene3d.props("placing")).toBeNull();

    wrapper.unmount();
  });

  it("keeps floor furniture out of walls in 2D and 3D and reports when it does not fit", async () => {
    const { wrapper } = mountEditor({ seed: furnishedSeed() })
    await flushPromises();
    await wrapper.find('[data-view="3d"]').trigger("click");
    await vi.dynamicImportSettled();
    await flushPromises();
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
    const { wrapper } = mountEditor({ seed: furnishedSeed(), snapshot })
    await flushPromises();
    await wrapper.find('[data-view="3d"]').trigger("click");
    await vi.dynamicImportSettled();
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


  it("without blockInvalidSave it points out misplaced furniture and still emits save", async () => {
    const seed = furnishedSeed();
    const { wrapper, draft } = mountEditor({ seed, props: { blockInvalidSave: false } });
    draft.document.furniture["left"].x = -3000;
    await wrapper.setProps({ revision: 1 });
    expect(wrapper.text()).toContain("1 件在房间外");

    await wrapper.findAll("button").find((btn) => btn.text() === "保存布局")!.trigger("click");
    expect(wrapper.emitted("save")).toHaveLength(1);
    expect(wrapper.text()).toContain("有 1 件家具落在房间外，请拖回房间内。");
    expect(wrapper.find(".selected-name").text()).toBe("书桌");

    // 使用方随后给出的保存结果不会盖掉这条提示
    await wrapper.setProps({ message: { type: "success", text: "已保存" } });
    expect(wrapper.text()).toContain("已保存");
    expect(wrapper.text()).toContain("有 1 件家具落在房间外");
    wrapper.unmount();
  });

  it("shows external messages and clears them when they are withdrawn", async () => {
    const { wrapper } = mountEditor({ props: { message: { type: "error", text: "保存失败" } } });
    expect(wrapper.text()).toContain("保存失败");
    await wrapper.setProps({ message: { type: "success", text: "布局已保存。" } });
    expect(wrapper.text()).not.toContain("保存失败");
    expect(wrapper.text()).toContain("布局已保存。");
    await wrapper.setProps({ message: undefined });
    expect(wrapper.text()).not.toContain("布局已保存。");
    wrapper.unmount();
  });

  it("emits change for user edits only", async () => {
    const { wrapper, draft } = mountEditor({ seed: furnishedSeed() });
    await wrapper.find('[data-view="3d"]').trigger("click");
    await vi.dynamicImportSettled();
    await flushPromises();
    const scene3d = wrapper.findComponent({ name: "PlanScene3D" });
    scene3d.vm.$emit("select", "left");
    await flushPromises();
    draft.move("right", 9500, 3000);
    await wrapper.setProps({ revision: 1 });
    expect(wrapper.emitted("change")).toBeUndefined();

    scene3d.vm.$emit("move", "left", { x: 2000, y: 4000 });
    expect(wrapper.emitted("change")).toHaveLength(1);
    wrapper.unmount();
  });

  it("shows a fixed title, or lets the plan name be edited when no title is given", async () => {
    const { wrapper, draft } = mountEditor();
    const input = wrapper.find<HTMLInputElement>("input.editor-title");
    expect(input.element.value).toBe("两室一厅");
    await typeInto(input.element, "  我的家 ");
    // 输入期间画布重绘，不能写回旧名
    await wrapper.setProps({ revision: 1 });
    expect(input.element.value).toBe("  我的家 ");
    await input.trigger("change");
    expect(draft.document.name).toBe("我的家");
    expect(input.element.value).toBe("我的家");
    expect(wrapper.emitted("change")).toHaveLength(1);

    // 清空时恢复原名
    await input.setValue(" ");
    await input.trigger("change");
    expect(input.element.value).toBe("我的家");
    expect(wrapper.emitted("change")).toHaveLength(1);

    await wrapper.find('[data-testid="undo-btn"]').trigger("click");
    expect(input.element.value).toBe("两室一厅");

    await wrapper.setProps({ title: "阳光花园 两室一厅" });
    expect(wrapper.find("h2.editor-title").text()).toBe("阳光花园 两室一厅");
    expect(wrapper.find("input.editor-title").exists()).toBe(false);
    wrapper.unmount();
  });

  it("undoes and redoes a whole drag as one step, by button and by keyboard", async () => {
    const { wrapper, draft } = mountEditor({ seed: furnishedSeed() });
    attachIdentityCtm(wrapper);
    const disabled = (id: string) => (wrapper.find(`[data-testid="${id}"]`).element as HTMLButtonElement).disabled;
    const press = async (init: KeyboardEventInit, target: EventTarget = window) => {
      target.dispatchEvent(new KeyboardEvent("keydown", { bubbles: true, ...init }));
      await flushPromises();
    };
    const svg = wrapper.find(".plan-canvas").element;
    const desk = () => draft.document.furniture["left"].x;
    expect([disabled("undo-btn"), disabled("redo-btn")]).toEqual([true, true]);

    // 只点选不算修改
    dispatchPointer(wrapper.findAll(".plan-furniture")[0].element, "pointerdown", 3000, 3000);
    dispatchPointer(svg, "pointerup", 3000, 3000);
    await flushPromises();
    expect(disabled("undo-btn")).toBe(true);

    dispatchPointer(wrapper.findAll(".plan-furniture")[0].element, "pointerdown", 3000, 3000);
    for (const x of [2900, 2700, 2400]) dispatchPointer(svg, "pointermove", x, 3000);
    // 拖动途中不响应快捷键
    await press({ key: "z", ctrlKey: true });
    expect(desk()).toBe(2400);
    dispatchPointer(svg, "pointerup", 2400, 3000);
    await flushPromises();
    expect([disabled("undo-btn"), disabled("redo-btn")]).toEqual([false, true]);

    await wrapper.find('[data-testid="undo-btn"]').trigger("click");
    expect(desk()).toBe(3000);
    expect([disabled("undo-btn"), disabled("redo-btn")]).toEqual([true, false]);
    await wrapper.find('[data-testid="redo-btn"]').trigger("click");
    expect(desk()).toBe(2400);

    await press({ key: "z", metaKey: true });
    expect(desk()).toBe(3000);
    await press({ key: "Z", metaKey: true, shiftKey: true });
    expect(desk()).toBe(2400);
    await press({ key: "z", ctrlKey: true });
    await press({ key: "y", ctrlKey: true });
    expect(desk()).toBe(2400);

    // 输入框内由浏览器处理；保存期间不响应
    await press({ key: "z", ctrlKey: true }, wrapper.find("input").element);
    await wrapper.setProps({ saving: true });
    await press({ key: "z", ctrlKey: true });
    expect(desk()).toBe(2400);
    wrapper.unmount();
  });

  it("merges typing, holding and arrow keys in a number input into one step each", async () => {
    const { wrapper, draft } = mountEditor({ seed: furnishedSeed() });
    document.body.appendChild(wrapper.element);
    attachIdentityCtm(wrapper);
    const svg = wrapper.find(".plan-canvas").element;
    const canvasDown = () => dispatchPointer(wrapper.findAll(".plan-furniture")[0].element, "pointerdown", 3000, 3000);
    canvasDown();
    dispatchPointer(svg, "pointerup", 3000, 3000);
    await flushPromises();
    const input = () => wrapper.find<HTMLInputElement>('[data-testid="rotation-input"] input');
    const rotation = () => draft.document.furniture["left"].rotation;
    const undo = () => wrapper.find('[data-testid="undo-btn"]').trigger("click");

    // 逐字输入：画布实时更新，点画布后失焦并记为一步
    input().element.focus();
    for (const text of ["1", "13", "135"]) {
      await typeInto(input().element, text);
      expect(rotation()).toBe(Number(text));
    }
    expect((wrapper.find('[data-testid="undo-btn"]').element as HTMLButtonElement).disabled).toBe(false);
    canvasDown();
    dispatchPointer(svg, "pointerup", 3000, 3000);
    await flushPromises();
    expect(document.activeElement).not.toBe(input().element);
    await undo();
    expect(rotation()).toBe(0);
    expect(draft.canUndo()).toBe(false);

    // 按住加号，途中不响应撤销
    const plus = wrapper.find('[data-testid="rotation-input"] .el-input-number__increase');
    vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout", "setInterval", "clearInterval"] });
    await plus.trigger("mousedown", { button: 0 });
    await vi.advanceTimersByTimeAsync(1500);
    const held = rotation();
    expect(held).toBeGreaterThan(3);
    await undo();
    expect(rotation()).toBe(held);
    document.dispatchEvent(new MouseEvent("mouseup", { bubbles: true }));
    vi.useRealTimers();
    await flushPromises();
    await undo();
    expect(rotation()).toBe(0);
    expect(draft.canUndo()).toBe(false);

    for (let i = 0; i < 4; i += 1) await input().trigger("keydown", { key: "ArrowUp", code: "ArrowUp" });
    await input().trigger("keyup", { key: "ArrowUp", code: "ArrowUp" });
    expect(rotation()).toBeGreaterThan(0);
    await undo();
    expect(rotation()).toBe(0);
    expect(draft.canUndo()).toBe(false);
    wrapper.unmount();
  });

  it("keeps a drag as one step when undo is pressed or the view is switched halfway", async () => {
    const { wrapper, draft } = mountEditor({ seed: furnishedSeed() });
    attachIdentityCtm(wrapper);
    const svg = () => wrapper.find(".plan-canvas").element;
    const down = () => dispatchPointer(wrapper.findAll(".plan-furniture")[0].element, "pointerdown", 3000, 3000);
    const x = () => draft.document.furniture["left"].x;
    draft.rename("新名字");
    await wrapper.setProps({ revision: 1 });

    down();
    dispatchPointer(svg(), "pointermove", 2800, 3000);
    await flushPromises();
    await wrapper.find('[data-testid="undo-btn"]').trigger("click");
    expect(x()).toBe(2800);
    for (const to of [2700, 2600, 2500]) dispatchPointer(svg(), "pointermove", to, 3000);
    dispatchPointer(svg(), "pointerup", 2500, 3000);
    await flushPromises();
    await wrapper.find('[data-testid="undo-btn"]').trigger("click");
    expect([x(), draft.document.name]).toEqual([3000, "新名字"]);

    down();
    dispatchPointer(svg(), "pointermove", 2800, 3000);
    await wrapper.find('[data-view="3d"]').trigger("click");
    await vi.dynamicImportSettled();
    await flushPromises();
    draft.rename("另一个名字");
    await wrapper.setProps({ revision: 2 });
    await wrapper.find('[data-testid="undo-btn"]').trigger("click");
    expect([x(), draft.document.name]).toEqual([2800, "新名字"]);
    await wrapper.find('[data-testid="undo-btn"]').trigger("click");
    expect(x()).toBe(3000);
    wrapper.unmount();
  });

  it("records a 3D wall decor move, including its height, as one step", async () => {
    const { wrapper, draft } = mountEditor({ seed: furnishedSeed() });
    const art = draft.add("wall-art", { x: 5800, y: 3000 })!;
    const before = JSON.stringify(draft.document);
    await wrapper.find('[data-view="3d"]').trigger("click");
    await vi.dynamicImportSettled();
    await flushPromises();
    wrapper.findComponent({ name: "PlanScene3D" }).vm.$emit("move", art, { x: 5800, y: 2000 }, 1700);
    await flushPromises();
    expect(draft.document.furniture[art]).toMatchObject({ elevation: 1700 });
    await wrapper.find('[data-testid="undo-btn"]').trigger("click");
    expect(JSON.stringify(draft.document)).toBe(before);
    wrapper.unmount();
  });

  it("asks for a new catalog when entering 3D after the links have expired", async () => {
    const now = vi.spyOn(Date, "now");
    const start = 1_000_000;
    now.mockReturnValue(start);
    const { wrapper } = mountEditor({ seed: furnishedSeed() });
    await wrapper.find('[data-view="3d"]').trigger("click");
    expect(wrapper.emitted("refreshCatalog")).toBeUndefined();
    await wrapper.find('[data-view="2d"]').trigger("click");

    now.mockReturnValue(start + 900_000);
    await wrapper.find('[data-view="3d"]').trigger("click");
    expect(wrapper.emitted("refreshCatalog")).toHaveLength(1);
    now.mockRestore();
    wrapper.unmount();
  });

  it("on touch, moves the picture until the furniture has been tapped", async () => {
    const { wrapper, draft } = mountEditor({ seed: furnishedSeed() });
    attachIdentityCtm(wrapper);
    const svg = wrapper.find(".plan-canvas").element as SVGSVGElement;
    svg.getBoundingClientRect = () => new DOMRect(0, 0, 12000, 6000);
    const desk = () => wrapper.find('[data-furniture-id="left"]').element;
    const touch = async (type: string, x: number, y: number) => {
      const event = new MouseEvent(type, { bubbles: true, cancelable: true, clientX: x, clientY: y });
      Object.defineProperties(event, { pointerId: { value: 1 }, pointerType: { value: "touch" } });
      desk().dispatchEvent(event);
      await flushPromises();
    };
    const swipe = async (to: number) => {
      await touch("pointerdown", 3000, 3000);
      await touch("pointermove", to, 3000);
      await touch("pointerup", to, 3000);
    };
    const viewBox = () => wrapper.find(".plan-canvas").attributes("viewBox");
    const before = viewBox();

    await swipe(3300);
    expect(draft.document.furniture["left"].x).toBe(3000);
    expect(viewBox()).not.toBe(before);

    const panned = viewBox();
    await swipe(3000);
    expect(wrapper.find('[data-testid="undo-btn"]').attributes("disabled")).toBeDefined();
    await swipe(3300);
    expect(draft.document.furniture["left"].x).toBeGreaterThan(3000);
    expect(viewBox()).toBe(panned);
    wrapper.unmount();
  });

  /** 画布 1 像素对应 1 毫米的触屏环境。 */
  function touchEditor(seed = furnishedSeed()) {
    const { wrapper, draft } = mountEditor({ seed });
    attachIdentityCtm(wrapper);
    const svg = wrapper.find(".plan-canvas").element as SVGSVGElement;
    svg.getBoundingClientRect = () => new DOMRect(0, 0, 12000, 6000);
    const send = async (type: string, x: number, y: number, id = 1) => {
      const event = new MouseEvent(type, { bubbles: true, cancelable: true, clientX: x, clientY: y });
      Object.defineProperties(event, { pointerId: { value: id }, pointerType: { value: "touch" } });
      svg.dispatchEvent(event);
      await flushPromises();
    };
    const tap = async (x: number, y: number) => {
      await send("pointerdown", x, y);
      await send("pointerup", x, y);
    };
    const selected = () => wrapper.find("[data-furniture-id].selected, .plan-furniture.selected, .selected[data-furniture-id]");
    const undoable = () => wrapper.find('[data-testid="undo-btn"]').attributes("disabled") === undefined;
    return { wrapper, draft, send, tap, selected, undoable };
  }

  it("on touch, ignores jitter and restores the furniture when a second finger lands", async () => {
    const { wrapper, draft, send, tap, undoable } = touchEditor();
    const x = () => draft.document.furniture["left"].x;
    await tap(3000, 3000);
    await send("pointerdown", 3000, 3000);
    await send("pointermove", 3005, 3003);
    await send("pointerup", 3005, 3003);
    expect([x(), undoable()]).toEqual([3000, false]);

    await send("pointerdown", 3000, 3000);
    await send("pointermove", 3300, 3000);
    expect(x()).toBeGreaterThan(3000);
    await send("pointerdown", 3600, 3000, 2);
    expect([x(), undoable()]).toEqual([3000, false]);
    await send("pointerup", 3600, 3000, 2);
    await send("pointerup", 3300, 3000);
    wrapper.unmount();
  });

  it("on touch, can select a smaller item lying on the selected one", async () => {
    const { wrapper, draft, send, tap } = touchEditor();
    const plant = draft.add("plant", { x: 1500, y: 1500 }, { width: 300, depth: 300 })!;
    draft.replace("left", { categoryId: "rug", presetId: "rug-1", width: 3000, depth: 2000, height: 20 });
    draft.move("left", 3000, 3000);
    draft.move(plant, 3000, 3000);
    await wrapper.setProps({ revision: 1 });
    const at = { ...draft.document.furniture[plant] };
    const rug = { ...draft.document.furniture["left"] };
    expect(Math.abs(at.x - rug.x) < 1500 && Math.abs(at.y - rug.y) < 1000).toBe(true);
    await tap(rug.x - 1300, rug.y - 800);
    await send("pointerdown", at.x, at.y);
    await send("pointermove", at.x + 200, at.y);
    await send("pointerup", at.x + 200, at.y);
    expect(draft.document.furniture["left"].x).toBe(rug.x);
    await tap(at.x, at.y);
    await send("pointerdown", at.x, at.y);
    await send("pointermove", at.x + 200, at.y);
    await send("pointerup", at.x + 200, at.y);
    expect(draft.document.furniture["left"].x).toBe(rug.x);
    expect(draft.document.furniture[plant].x).not.toBe(at.x);
    wrapper.unmount();
  });

  it("on touch, drags a selected wall from beside it", async () => {
    const { wrapper, send, tap } = touchEditor();
    await wrapper.find('[data-mode="wall"]').trigger("click");
    await tap(6000, 3000);
    await send("pointerdown", 6115, 3000);
    await send("pointermove", 6415, 3000);
    expect(wrapper.find('[data-testid="wall-drag-preview"]').exists()).toBe(true);
    await send("pointercancel", 6415, 3000);
    wrapper.unmount();
  });

  it("uses a drawer below the canvas on narrow screens", async () => {
    vi.stubGlobal("matchMedia", (query: string) => ({ matches: query.includes("max-width"), addEventListener() {}, removeEventListener() {} }));
    const { wrapper } = mountEditor({ seed: furnishedSeed(), props: { saveText: "保存" } });
    expect(wrapper.find(".toolbar-heading").exists()).toBe(false);
    expect(wrapper.find(".editor-toolbar").text().replace(/\s+/g, "")).toBe("2D3D撤销重做保存");
    const open = () => wrapper.find('[data-testid="toggle-panel-btn"]').text();
    expect(open()).toBe("收起");
    // 选好家具后让出画布，放好后再展开。
    await wrapper.find(".catalog-card").trigger("click");
    expect(open()).toBe("展开");
    wrapper.unmount();
    vi.unstubAllGlobals();
  });

  it("places catalog on the left, selected actions on the right with adjust/replace tabs instead of a dialog", async () => {
    const { wrapper, draft } = mountEditor({ seed: furnishedSeed() });
    await flushPromises();
    attachIdentityCtm(wrapper);

    // 左侧为添加家具，中间为画布，未选中时右侧不渲染操作栏
    const children = [...wrapper.find(".plan-stage").element.children].map((el) => el.className);
    expect(children[0]).toContain("plan-catalog");
    expect(children[1]).toContain("canvas-shell");
    expect(wrapper.find('[data-testid="selected-panel"]').exists()).toBe(false);

    // 选中已有家具后，右侧出现「调整家具」与「替换家具」两个页签，默认在「调整家具」
    const before = { ...draft.document.furniture["left"] };
    const leftFurniture = wrapper.find('.plan-furniture[data-furniture-id="left"]');
    await leftFurniture.trigger("pointerdown", { button: 0 });
    await wrapper.find(".plan-canvas").trigger("pointerup", { button: 0 });
    await flushPromises();
    const afterSelectChildren = [...wrapper.find(".plan-stage").element.children].map((el) => el.className);
    expect(afterSelectChildren[0]).toContain("plan-catalog");
    expect(afterSelectChildren[1]).toContain("canvas-shell");
    expect(afterSelectChildren[2]).toContain("plan-actions");
    expect(wrapper.find('[data-testid="selected-tab-adjust"]').classes()).toContain("active");
    expect(wrapper.find('[data-testid="adjust-furniture-panel"]').exists()).toBe(true);

    // 切到「替换家具」页签：直接在右侧加宽展示选款面板，不使用弹窗
    await wrapper.find('[data-testid="selected-tab-replace"]').trigger("click");
    await flushPromises();
    expect(wrapper.find('[data-testid="selected-panel"]').classes()).toContain("plan-actions-wide");
    const replacePanel = wrapper.find('[data-testid="replace-furniture-panel-2d"]');
    expect(replacePanel.exists()).toBe(true);
    expect(replacePanel.find(".replace-card-icon").exists()).toBe(true);

    // 切换到「全部」并替换为书桌，保留原坐标，并可继续留在替换页签或撤销
    await replacePanel.find('[data-testid="replace-scope-all"]').trigger("click");
    await flushPromises();
    await replacePanel.find('[data-replace-entry="desk"]').trigger("click");
    await flushPromises();
    expect(draft.document.furniture["left"].categoryId).toBe("desk");
    expect(draft.document.furniture["left"].x).toBe(before.x);
    expect(draft.document.furniture["left"].y).toBe(before.y);
    expect(wrapper.find('[data-testid="replace-furniture-panel-2d"]').exists()).toBe(true);

    // 切回「调整家具」页签后可正常查看调整控件
    await wrapper.find('[data-testid="selected-tab-adjust"]').trigger("click");
    await flushPromises();
    expect(wrapper.find('[data-testid="adjust-furniture-panel"]').exists()).toBe(true);
    expect(wrapper.find('[data-testid="selected-panel"]').classes()).not.toContain("plan-actions-wide");

    // 点击画布空白处时，右侧操作面板保持不变，不会自动关闭
    dispatchPointer(wrapper.find(".canvas-backdrop").element, "pointerdown", 2000, 2000, 0);
    await flushPromises();
    expect(wrapper.find('[data-testid="selected-panel"]').exists()).toBe(true);
    expect(wrapper.find('[data-testid="adjust-furniture-panel"]').exists()).toBe(true);

    // 支持撤销恢复为原家具
    await wrapper.find('[data-testid="undo-btn"]').trigger("click");
    await flushPromises();
    expect(draft.document.furniture["left"].categoryId).toBe(before.categoryId);

    // 点击右侧面板关闭按钮取消选中，右侧操作栏收起
    await wrapper.find(".panel-close-btn").trigger("click");
    await flushPromises();
    expect(wrapper.find('[data-testid="selected-panel"]').exists()).toBe(false);

    wrapper.unmount();
  });

  it("renders regenerate layout button in bottom-right zoom controls and regenerates after confirmation", async () => {
    const { wrapper, draft } = mountEditor();
    await flushPromises();

    const controls = wrapper.find('[data-testid="canvas-zoom-controls"]');
    const btn = controls.find('[data-testid="regenerate-layout-btn"]');
    expect(btn.exists()).toBe(true);
    expect(btn.text()).toContain("重新生成布局");

    const manual = draft.add("sofa", { x: 3000, y: 3000 })!;
    expect(draft.document.furniture[manual]).toBeDefined();

    // 取消二次确认时不应改动家具
    const confirmSpy = vi.spyOn(ElMessageBox, "confirm").mockRejectedValueOnce("cancel" as never);
    await btn.trigger("click");
    await flushPromises();
    expect(confirmSpy).toHaveBeenCalledTimes(1);
    expect(draft.document.furniture[manual]).toBeDefined();

    // 确认后重新生成布局并触发 change，且支持撤销恢复
    confirmSpy.mockResolvedValueOnce("confirm" as never);
    await btn.trigger("click");
    await flushPromises();
    expect(confirmSpy).toHaveBeenCalledTimes(2);
    expect(draft.document.furniture[manual]).toBeUndefined();
    expect(wrapper.emitted("change")?.length).toBeGreaterThan(0);

    await wrapper.find('[data-testid="undo-btn"]').trigger("click");
    await flushPromises();
    expect(draft.document.furniture[manual]).toBeDefined();

    confirmSpy.mockRestore();
    wrapper.unmount();
  });
});
