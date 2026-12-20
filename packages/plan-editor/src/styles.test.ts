import type { components } from "@tonycc/api-client";
import { describe, expect, it } from "vitest";
import { createLayoutDraft } from "./draft";
import { isWallMounted } from "./internal/floor-items";
import { catalog } from "./internal/layout-candidates";
import { usage } from "./internal/layout-space";
import { furniture } from "./internal/layout-candidates";
import { furnitureStyle, furnitureStyles, stylePresetId } from "./internal/styles";
import { furnitureShapes, shapeCategories, styleShapeKeys } from "./view2d/furniture-shapes";
import { furnitureSvgNodes, type FurnitureSvgNode } from "./view2d/svg-shapes";

type Snapshot = components["schemas"]["StructureSnapshot"];
const SNAPSHOT_ID = "00000000-0000-4000-8000-000000000001";
const NEW_CATEGORIES = [
  "floor-lamp", "plant", "floor-air-conditioner", "air-purifier", "piano", "bay-cushion",
  "kitchen-island", "dishwasher", "bathtub", "treadmill", "water-heater", "wall-air-conditioner",
];

function room(): Snapshot {
  const loop = (points: number[][]) => ({ curves: points.map(([x, y], i) => ({ p0: { x, y }, p1: { x: points[(i + 1) % points.length][0], y: points[(i + 1) % points.length][1] } })) });
  return {
    id: SNAPSHOT_ID, floor_plan_snapshot_id: "00000000-0000-4000-8000-000000000002",
    rooms: [{ id: "r0", roomName: "客厅", roomType: "living", roomContour: loop([[100, 100], [5900, 100], [5900, 4900], [100, 4900]]) }],
    walls: loop([[0, 0], [6000, 0], [6000, 5000], [0, 5000]]).curves.map((location, i) => ({ id: `w${i}`, location, thickness: 200 })),
    openings: [], element_mesh_summary: [],
  } as unknown as Snapshot;
}
const draft = () => createLayoutDraft({ snapshot: room(), planId: "plan-1", name: "户型", saved: null, version: null, structureSnapshotId: SNAPSHOT_ID });

/** 图元的外接范围（局部毫米坐标，含线宽外的几何本身）。 */
function extent(node: FurnitureSvgNode): [number, number, number, number] {
  switch (node.kind) {
    case "rect": return [node.x, node.y, node.x + node.width, node.y + node.height];
    case "line": return [Math.min(node.x1, node.x2), Math.min(node.y1, node.y2), Math.max(node.x1, node.x2), Math.max(node.y1, node.y2)];
    case "circle": return [node.cx - node.r, node.cy - node.r, node.cx + node.r, node.cy + node.r];
    case "ellipse": return [node.cx - node.rx, node.cy - node.ry, node.cx + node.rx, node.cy + node.ry];
    case "polyline": {
      const points = node.points.split(" ").map((p) => p.split(",").map(Number));
      return [Math.min(...points.map((p) => p[0])), Math.min(...points.map((p) => p[1])), Math.max(...points.map((p) => p[0])), Math.max(...points.map((p) => p[1]))];
    }
  }
}
function expectInside(categoryId: string, presetId: string, width: number, depth: number) {
  const { nodes } = furnitureSvgNodes({ categoryId, presetId, width, depth });
  expect(nodes.length, `${presetId} ${width}×${depth}`).toBeGreaterThan(1);
  for (const node of nodes) {
    const [minX, minY, maxX, maxY] = extent(node);
    const label = `${presetId} ${width}×${depth} ${node.kind}`;
    expect(minX, label).toBeGreaterThanOrEqual(-1e-6);
    expect(minY, label).toBeGreaterThanOrEqual(-1e-6);
    expect(maxX, label).toBeLessThanOrEqual(width + 1e-6);
    expect(maxY, label).toBeLessThanOrEqual(depth + 1e-6);
  }
}
const scaled = ([width, depth]: number[]) => [[width, depth], [width * .6, depth * .6], [width * 1.6, depth * 1.6], [width * 1.5, depth * .7], [width * .7, depth * 1.5]];

describe("furniture styles", () => {
  it("adds 16 styles and 12 hidden categories", () => {
    expect(furnitureStyles).toHaveLength(16);
    for (const style of furnitureStyles) {
      expect(catalog.categories[style.categoryId], style.key).toBeDefined();
      expect(Math.min(style.width, style.depth, style.height), style.key).toBeGreaterThan(0);
    }
    expect(Object.entries(catalog.categories).filter(([, c]) => c.hidden).map(([id]) => id).sort()).toEqual([...NEW_CATEGORIES].sort());
    expect(draft().categories().map((c) => c.id)).not.toContain("bathtub");
    // 自动布局模板不使用新增品类
    expect(Object.values(catalog.templates).flat().filter((id) => NEW_CATEGORIES.includes(id))).toEqual([]);
  });

  it("draws 19 new legends, every one inside its footprint", () => {
    expect(NEW_CATEGORIES.every((id) => shapeCategories.includes(id))).toBe(true);
    expect(styleShapeKeys).toHaveLength(7);
    for (const id of NEW_CATEGORIES) for (const [w, d] of scaled(catalog.categories[id].sizes[0])) expectInside(id, `${id}-1`, w, d);
    for (const style of furnitureStyles) for (const [w, d] of scaled([style.width, style.depth])) expectInside(style.categoryId, stylePresetId(style.key), w, d);
  });

  it("draws a style's own legend only for its category", () => {
    const corner = { ...furniture("sofa", [2800, 1700, 820], 0, 0, 0), presetId: stylePresetId("sofa-corner") };
    const plain = furniture("sofa", [2800, 1700, 820], 0, 0, 0);
    expect(furnitureShapes(corner)).not.toEqual(furnitureShapes(plain));
    expect(furnitureStyle({ categoryId: "chair", presetId: stylePresetId("sofa-corner") })).toBeUndefined();
    // 沿用品类图例的款式与品类默认款一致
    const tall = { ...furniture("bookshelf", [1600, 350, 1800], 0, 0, 0), presetId: stylePresetId("bookshelf-large") };
    expect(furnitureShapes(tall)).toEqual(furnitureShapes(furniture("bookshelf", [1600, 350, 1800], 0, 0, 0)));
  });

  it("keeps a style's own size in the draft", () => {
    const d = draft();
    const id = d.add("sofa", { x: 3000, y: 2500 }, { presetId: stylePresetId("sofa-corner") })!;
    expect(d.document.furniture[id]).toMatchObject({ presetId: "style:sofa-corner", width: 2800, depth: 1700, height: 820 });
    expect(d.sizeOptions(id)).toEqual([{ width: 2800, depth: 1700, height: 820 }]);
    d.resize(id, -1);
    expect(d.document.furniture[id]).toMatchObject({ presetId: "style:sofa-corner", width: 2800 });
    expect(d.scaleTo(id, 2400, 1500, "free")).toBe(true);
    expect(d.document.furniture[id]).toMatchObject({ presetId: "style:sofa-corner", width: 2400, depth: 1500 });
    const copy = d.duplicate(id)!;
    expect(d.document.furniture[copy].presetId).toBe("style:sofa-corner");
    const sofa = d.add("sofa", { x: 3000, y: 4000 })!;
    expect(d.replace(sofa, { categoryId: "sofa", presetId: stylePresetId("sofa-corner") })).toBe(true);
    expect(d.document.furniture[sofa]).toMatchObject({ width: 2800, depth: 1700 });
  });

  it("mounts the water heater and wall air conditioner at their default heights", () => {
    const d = draft();
    for (const [categoryId, elevation] of [["water-heater", 1300], ["wall-air-conditioner", 2100]] as const) {
      expect(isWallMounted({ categoryId })).toBe(true);
      const id = d.add(categoryId, { x: 3000, y: 150 })!;
      expect(d.document.furniture[id]).toMatchObject({ categoryId, elevation });
    }
    expect(d.document.furniture[d.add("water-heater", { x: 1500, y: 150 })!]).toMatchObject({ width: 800, depth: 450, height: 880 });
  });

  it("leaves no usage space in front of decor, the bay cushion and the island", () => {
    for (const id of ["plant", "floor-lamp", "air-purifier", "floor-air-conditioner", "bay-cushion", "kitchen-island"])
      expect(usage(furniture(id, catalog.categories[id].sizes[0], 0, 0, 0)), id).toEqual([]);
    for (const id of ["piano", "dishwasher", "bathtub", "treadmill"])
      expect(usage(furniture(id, catalog.categories[id].sizes[0], 0, 0, 0)), id).toHaveLength(1);
  });
});
