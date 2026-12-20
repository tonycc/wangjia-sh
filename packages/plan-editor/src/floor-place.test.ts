import type { components } from "@tonycc/api-client";
import { describe, expect, it } from "vitest";
import { createLayoutDraft, type LayoutDraft } from "./draft";
import { freeCenters, nearestCenter } from "./internal/floor-place";
import { box, overlapArea, polygon } from "./internal/geometry";
import type { Region } from "./internal/projection";
import { floorObstacles } from "./internal/topology";

const loop = (points: number[][]) => ({
  curves: points.map(([x, y], i) => {
    const [u, v] = points[(i + 1) % points.length];
    return { p0: { x, y }, p1: { x: u, y: v } };
  }),
});

/** 两间 5800 见方的卧室，中间隔着 200mm 的墙。 */
function open(): LayoutDraft {
  const outline = loop([[0, 0], [12000, 0], [12000, 6000], [0, 6000]]).curves;
  const draft = createLayoutDraft({
    snapshot: {
      id: "00000000-0000-4000-8000-000000000001",
      floor_plan_snapshot_id: "00000000-0000-4000-8000-000000000002",
      rooms: [
        { id: "left", roomName: "左卧", roomType: "bedroom", roomContour: loop([[100, 100], [5900, 100], [5900, 5900], [100, 5900]]) },
        { id: "right", roomName: "右卧", roomType: "bedroom", roomContour: loop([[6100, 100], [11900, 100], [11900, 5900], [6100, 5900]]) },
      ],
      walls: [
        ...outline.map((location, i) => ({ id: `o${i}`, location, thickness: 200 })),
        { id: "split", location: { p0: { x: 6000, y: 0 }, p1: { x: 6000, y: 6000 } }, thickness: 200 },
      ],
      openings: [],
      element_mesh_summary: [],
    },
    planId: "plan-1", name: "两居", saved: null, version: null,
    structureSnapshotId: "00000000-0000-4000-8000-000000000001",
  });
  return draft;
}

const item = (draft: LayoutDraft, id: string) => draft.document.furniture[id];

function expectClear(draft: LayoutDraft, id: string) {
  const { x, y, width, depth, rotation } = item(draft, id);
  const body = box(x, y, width, depth, rotation);
  expect(draft.roomAt({ x, y })).toBeTruthy();
  // 坐标取整到 0.001mm，容许由此产生的极小重叠。
  for (const wall of floorObstacles(draft.document)) expect(overlapArea(wall, body)).toBeLessThan(10);
}

describe("落地家具避开墙", () => {
  it("拖动时停在墙边并沿墙滑动，拖进另一间房后移到那一间", () => {
    const draft = open();
    const id = draft.add("desk", { x: 3000, y: 3000 }, { width: 1000, depth: 600 })!;
    draft.move(id, 5800, 3000);
    expect(item(draft, id)).toMatchObject({ x: 5400, y: 3000 });
    draft.move(id, 5950, 4000);
    expect(item(draft, id)).toMatchObject({ x: 5400, y: 4000 });
    draft.move(id, 6150, 4000);
    expect(item(draft, id)).toMatchObject({ x: 6600, y: 4000 });
    draft.move(id, 20000, 9000);
    expect(item(draft, id)).toMatchObject({ x: 11400, y: 5600 });
    draft.move(id, 9000, 3000);
    expect(item(draft, id)).toMatchObject({ x: 9000, y: 3000 });
  });

  it("任意位置、角度和尺寸都不嵌入墙体，且预览与结果一致", () => {
    const draft = open();
    const id = draft.add("desk", { x: 3000, y: 3000 }, { width: 1400, depth: 600 })!;
    for (let i = 0; i < 200; i += 1) {
      const point = { x: -1000 + (i * 977) % 14000, y: -1000 + (i * 613) % 8000 };
      draft.rotate(id, (i * 37) % 360);
      const target = draft.moveTarget(id, point)!;
      draft.move(id, point.x, point.y);
      expect(item(draft, id)).toMatchObject(target);
      draft.move(id, target.x, target.y);
      expect(Math.hypot(item(draft, id).x - target.x, item(draft, id).y - target.y)).toBeLessThan(0.01);
      expectClear(draft, id);
    }
  });

  it("虚拟分区不算墙，可以跨过去", () => {
    const draft = open();
    const id = draft.add("desk", { x: 3000, y: 3000 }, { width: 1000, depth: 600 })!;
    draft.updateWall(draft.wallAt({ x: 6000, y: 3000 })!, { structure: "virtual" });
    draft.move(id, 5900, 3000);
    expect(item(draft, id)).toMatchObject({ x: 5900, y: 3000 });
  });

  it("旋转和放大时被墙推开，转回或缩回后复位", () => {
    const draft = open();
    const id = draft.add("sofa", { x: 3000, y: 600 }, { width: 2400, depth: 900 })!;
    expect(draft.rotate(id, 90)).toBe(true);
    expect(item(draft, id)).toMatchObject({ x: 3000, y: 1300 });
    draft.rotate(id, -90);
    expect(item(draft, id)).toMatchObject({ x: 3000, y: 600, rotation: 0 });
    draft.scaleTo(id, 2400, 1600, "free");
    expect(item(draft, id)).toMatchObject({ y: 900, depth: 1600 });
    draft.scaleTo(id, 2400, 900, "free");
    expect(item(draft, id)).toMatchObject({ y: 600, depth: 900 });
  });

  it("房间放不下时保持原样", () => {
    const draft = open();
    const id = draft.add("sofa", { x: 3000, y: 3000 }, { width: 5800, depth: 900 })!;
    const before = JSON.stringify(item(draft, id));
    expect(draft.rotate(id, 5)).toBe(false);
    expect(draft.setSize(id, 5900, 900)).toBe(false);
    expect(draft.replace(id, { categoryId: "sofa", presetId: "x", width: 7000, depth: 900 })).toBe(false);
    expect(JSON.stringify(item(draft, id))).toBe(before);
    expect(draft.canUndo()).toBe(false);
    expect(draft.add("sofa", { x: 3000, y: 3000 }, { width: 6000, depth: 900 })).toBeNull();
    expect(draft.setSize(id, 2000, 900)).toBe(true);
  });

  it("添加、复制和换款时从墙边移开", () => {
    const draft = open();
    const id = draft.add("desk", { x: 120, y: 120 }, { width: 1000, depth: 600 })!;
    expect(item(draft, id)).toMatchObject({ x: 600, y: 400 });
    const corner = draft.add("desk", { x: 5880, y: 5880 }, { width: 1000, depth: 600 })!;
    const copy = draft.duplicate(corner)!;
    expect(Math.hypot(item(draft, copy).x - 5400, item(draft, copy).y - 5600)).toBeGreaterThan(100);
    expectClear(draft, copy);
    expect(draft.replace(id, { categoryId: "bed", presetId: "bed-1", width: 1800, depth: 2000 })).toBe(true);
    expect(item(draft, id)).toMatchObject({ x: 1000, y: 1100 });
    draft.undo();
    expect(item(draft, id)).toMatchObject({ x: 600, y: 400, width: 1000 });
  });

  it("已经嵌在墙里的家具不自动改动，下次拖动时回到房间内", () => {
    const draft = open();
    const id = draft.add("desk", { x: 3000, y: 3000 }, { width: 1000, depth: 600 })!;
    Object.assign(item(draft, id), { x: 5700 });
    expect(draft.seed().furniture[id].x).toBe(5700);
    draft.move(id, 5690, 3000);
    expect(item(draft, id).x).toBe(5400);
  });

  it("窗帘比墙面宽时仍可添加", () => {
    const draft = open();
    expect(draft.add("curtain", { x: 3000, y: 5800 }, { width: 6000, depth: 140 })).toBeTruthy();
  });
});

describe("freeCenters", () => {
  const region = { id: "r", polygon: box(1000, 1000, 2000, 2000) } as Region;

  it("避开凹形的柱子", () => {
    const pillar = polygon([{ x: 800, y: 800 }, { x: 1200, y: 800 }, { x: 1200, y: 900 }, { x: 900, y: 900 }, { x: 900, y: 1200 }, { x: 800, y: 1200 }]);
    const free = freeCenters(region, [pillar], { width: 100, depth: 100, rotation: 0 });
    const spot = nearestCenter(free, { x: 850, y: 850 })!;
    expect(overlapArea(pillar, box(spot.x, spot.y, 100, 100))).toBeLessThan(1);
    expect(nearestCenter(free, { x: 1050, y: 1050 })).toEqual({ x: 1050, y: 1050 });
  });

  it("与两墙间距正好相等时仍能放入，再宽就放不下", () => {
    const walls = [box(-100, 1000, 200, 4000), box(2100, 1000, 200, 4000)];
    const fit = nearestCenter(freeCenters(region, walls, { width: 2000, depth: 500, rotation: 0 }), { x: 700, y: 1000 });
    expect(Math.abs(fit!.x - 1000)).toBeLessThanOrEqual(1);
    expect(nearestCenter(freeCenters(region, walls, { width: 2010, depth: 500, rotation: 0 }), { x: 700, y: 1000 })).toBeNull();
  });
});
