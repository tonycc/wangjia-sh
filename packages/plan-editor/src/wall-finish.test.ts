import { describe, expect, it } from "vitest";
import { emptyDocument, regions, wallFinishes, wallMaterialOf, wallMaterials, type Document, type Wall, type WallFinish } from "./index";

const wall = (a: string, b: string, extra: Partial<Wall> = {}): Wall =>
  ({ a, b, thickness: 200, bottom: 0, top: 2800, structure: "partition", ...extra });
const room = (x: number, wallMaterialId?: string, extra: object = {}) =>
  ({ type: "bedroom", name: "房间", floorMaterialId: "floor-wood-1", floorElevation: 0, ceilingHeight: 2800, anchor: { x, y: 1500 }, wallMaterialId, ...extra });

/** 左右两间 4m×3m 的房间，中间隔墙在 x=4000。 */
function plan(split: Partial<Wall> = {}): Document {
  const d = emptyDocument("p", "s", "测试");
  d.nodes = { a: { x: 0, y: 0 }, b: { x: 4000, y: 0 }, c: { x: 8000, y: 0 }, d: { x: 8000, y: 3000 }, e: { x: 4000, y: 3000 }, f: { x: 0, y: 3000 } };
  d.walls = { ab: wall("a", "b"), bc: wall("b", "c"), cd: wall("c", "d"), de: wall("d", "e"), ef: wall("e", "f"), fa: wall("f", "a"), split: wall("b", "e", split) };
  d.rooms = { left: room(2000, "wall-tile-1"), right: room(6000, "wall-wood-1") };
  return d;
}
const finishes = (d: Document) => wallFinishes(d, regions(d));
const width = (f: WallFinish) => Math.hypot(f.end.x - f.start.x, f.end.y - f.start.y);
const area = (list: WallFinish[]) => list.reduce((sum, f) => sum + width(f) * (f.top - f.bottom), 0) / 1e6;
const on = (list: WallFinish[], roomId: string, wallId: string | null) => list.filter(f => f.roomId === roomId && f.wallId === wallId);
/** 点在墙面上的覆盖次数。 */
const covering = (list: WallFinish[], x: number, y: number, z: number) => list.filter(f => {
  const l = width(f), t = ((x - f.start.x) * (f.end.x - f.start.x) + (y - f.start.y) * (f.end.y - f.start.y)) / l;
  const off = (x - f.start.x) * f.inward.x + (y - f.start.y) * f.inward.y;
  return t > 0 && t < l && Math.abs(off) < 1 && z > f.bottom && z < f.top;
});

describe("wallMaterials", () => {
  it("编号唯一，未设置或不认识时按默认显示", () => {
    expect(new Set(wallMaterials.map(m => m.id)).size).toBe(wallMaterials.length);
    expect(wallMaterialOf({ wallMaterialId: "wall-tile-1" })?.texture).toEqual({ width: 300, height: 600 });
    for (const wallMaterialId of [undefined, null, "wall-future"]) expect(wallMaterialOf({ wallMaterialId })).toBeUndefined();
  });
});

describe("wallFinishes", () => {
  it("隔墙两侧分别属于各自的房间，四面墙各一块", () => {
    const list = finishes(plan());
    expect(list).toHaveLength(8);
    expect(area(list.filter(f => f.roomId === "left"))).toBeCloseTo((3.8 + 2.8) * 2 * 2.8, 3);
    const [l] = on(list, "left", "split"), [r] = on(list, "right", "split");
    expect([l.start.x, l.inward.x, l.materialId]).toEqual([3900, -1, "wall-tile-1"]);
    expect([r.start.x, r.inward.x, r.materialId]).toEqual([4100, 1, "wall-wood-1"]);
  });

  it("未设置或不认识的材质也生成墙面，材质为空", () => {
    const d = plan();
    d.rooms.left.wallMaterialId = undefined;
    d.rooms.right.wallMaterialId = "wall-future";
    expect(finishes(d)).toHaveLength(8);
    expect(finishes(d).every(f => f.materialId === null)).toBe(true);
  });

  it("虚拟分区不产生墙面，两侧各用自己的材质", () => {
    const list = finishes(plan({ structure: "virtual", thickness: 0 }));
    expect(on(list, "left", "split")).toEqual([]);
    expect(covering(list, 3950, 100, 1000).map(f => f.materialId)).toEqual(["wall-tile-1"]);
    expect(covering(list, 4050, 100, 1000).map(f => f.materialId)).toEqual(["wall-wood-1"]);
  });

  it("绕开门窗，窗下和门窗上方仍有墙面", () => {
    const d = plan({ bottom: -120 });
    const opening = { wallId: "split", hinge: null, swingSide: null };
    d.openings = {
      door: { ...opening, offset: 800, width: 900, sill: 120, head: 2220, kind: "swing_door" },
      window: { ...opening, offset: 2100, width: 800, sill: 1020, head: 2120, kind: "window" },
    };
    const list = on(finishes(d), "left", "split");
    expect(Math.min(...list.map(f => f.bottom))).toBe(0);
    expect(covering(list, 3900, 800, 1000)).toEqual([]);
    expect(covering(list, 3900, 2100, 1500)).toEqual([]);
    for (const [y, z] of [[800, 2200], [2100, 500], [2100, 2300], [1500, 1500]]) expect(covering(list, 3900, y, z)).toHaveLength(1);
    expect(area(list)).toBeCloseTo(2.8 * 2.8 - 0.9 * 2.1 - 0.8 * 1.1, 3);
  });

  it("矮墙到墙顶为止，底部不低于抬高的地面", () => {
    const d = plan({ top: 1100 });
    d.rooms.left.floorElevation = 150;
    const [f] = on(finishes(d), "left", "split");
    expect([f.bottom, f.top]).toEqual([150, 1100]);
  });

  it("墙垛三面都有墙面，且不重复", () => {
    const d = plan();
    d.nodes.p = { x: 2000, y: 0 };
    d.nodes.q = { x: 2000, y: 1000 };
    d.walls.ab.b = "p";
    d.walls.pb = wall("p", "b");
    d.walls.stub = wall("p", "q");
    const list = finishes(d);
    for (const [x, y] of [[1900, 600], [2100, 600], [2000, 1100]]) expect(covering(list, x, y, 1000).map(f => f.wallId)).toEqual(["stub"]);
    expect(covering(list, 1000, 100, 1000).map(f => f.wallId)).toEqual(["ab"]);
  });

  it("柱子与墙之间有极窄的缝时，同一朝向的墙面不重复", () => {
    const d = plan();
    d.structuralElements = { pillar: { kind: "pillar", polygon: [[1000, 100.01], [1400, 100.01], [1400, 400], [1000, 400]].map(([x, y]) => ({ x, y })), bottom: 0, top: 2800 } };
    const list = finishes(d);
    for (const x of [500, 1200, 2000]) expect(covering(list, x, 100, 1000).filter(f => f.inward.y > 0)).toHaveLength(1);
    expect(covering(list, 1200, 400, 1000).map(f => f.wallId)).toEqual([null]);
  });

  it("矮墙垛、矮柱和与地面平齐的矮墙上方，露出的墙面也算", () => {
    const stub = (top: number, bottom = 0) => {
      const d = plan();
      d.nodes.p = { x: 2000, y: 0 };
      d.nodes.q = { x: 2000, y: 1000 };
      d.walls.ab.b = "p";
      d.walls.pb = wall("p", "b");
      d.walls.stub = wall("p", "q", { bottom, top });
      return finishes(d);
    };
    const low = stub(1100);
    expect(covering(low, 1950, 100, 500)).toEqual([]);
    expect(covering(low, 1950, 100, 2000).map(f => [f.roomId, f.materialId])).toEqual([["left", "wall-tile-1"]]);
    expect(covering(low, 1900, 600, 500).map(f => f.wallId)).toEqual(["stub"]);
    expect(covering(low, 1900, 600, 2000)).toEqual([]);
    for (const z of [10, 1500, 2700]) expect(covering(stub(0, -120), 1950, 100, z)).toHaveLength(1);

    const d = plan();
    d.structuralElements = { pillar: { kind: "pillar", polygon: [[1000, 100], [1400, 100], [1400, 400], [1000, 400]].map(([x, y]) => ({ x, y })), bottom: 0, top: 2000 } };
    expect(covering(finishes(d), 1200, 100, 1000)).toEqual([]);
    expect(covering(finishes(d), 1200, 100, 2400).map(f => f.wallId)).toEqual(["ab"]);
  });

  it("矮隔墙上方露出的墙面以墙中线为界，分属两侧房间", () => {
    const list = finishes(plan({ top: 1100 }));
    expect(covering(list, 3950, 100, 2000).map(f => f.roomId)).toEqual(["left"]);
    expect(covering(list, 4050, 100, 2000).map(f => f.roomId)).toEqual(["right"]);
    expect(covering(list, 3950, 100, 500)).toEqual([]);
  });

  it("斜墙沿墙面生成，法线指向房间内", () => {
    const d = plan();
    d.nodes.f = { x: -1500, y: 3000 };
    const [f] = on(finishes(d), "left", "fa");
    const l = Math.hypot(1500, 3000);
    expect(f.inward.x).toBeCloseTo(3000 / l);
    expect(f.inward.y).toBeCloseTo(1500 / l);
    expect(f.start.x * f.inward.x + f.start.y * f.inward.y).toBeCloseTo(100, 1);
  });

  it("柱子与所在房间一致，梁和地面孔洞不产生墙面", () => {
    const d = plan();
    const square = (x: number) => [[x, 1000], [x + 400, 1000], [x + 400, 1400], [x, 1400]].map(([px, py]) => ({ x: px, y: py }));
    d.structuralElements = {
      pillar: { kind: "pillar", polygon: square(1000), bottom: 0, top: 2600 },
      beam: { kind: "beam", polygon: square(5000), bottom: 2400, top: 2800 },
      hole: { kind: "floor_hole", polygon: square(6500) },
    };
    const list = finishes(d).filter(f => f.wallId === null);
    expect(list).toHaveLength(4);
    expect(list.every(f => f.roomId === "left" && f.materialId === "wall-tile-1" && f.top === 2600)).toBe(true);
  });

  it("附属飘窗归入所属房间，隐藏的附属凹位不生成", () => {
    const d = plan();
    const rs = regions(d);
    const right = rs.find(r => r.id === "right")!;
    right.parentRoomId = "left";
    right.room = { ...right.room, type: "window_recess" };
    expect(wallFinishes(d, rs).every(f => f.roomId === "left" && f.materialId === "wall-tile-1")).toBe(true);
    right.room = { ...right.room, type: "enclosed_recess" };
    expect(wallFinishes(d, rs)).toHaveLength(4);
  });

  it("单面墙护墙格栅优先于整间房材质，隔墙两侧互不干扰", () => {
    const d = plan();
    const split = finishes(d).filter(f => f.wallId === "split");
    expect(split).toHaveLength(2);
    const leftSide = split.find(f => f.roomId === "left")!;
    const rightSide = split.find(f => f.roomId === "right")!;
    expect(leftSide.faceKey).toBeTruthy();
    expect(rightSide.faceKey).toBeTruthy();
    expect(leftSide.faceKey).not.toBe(rightSide.faceKey);

    d.rooms.left.wallFaceMaterials = { [leftSide.faceKey!]: "wall-grille-1" };
    const updated = finishes(d);
    const updatedLeftSplit = updated.find(f => f.roomId === "left" && f.wallId === "split")!;
    const updatedRightSplit = updated.find(f => f.roomId === "right" && f.wallId === "split")!;
    const updatedLeftOther = updated.filter(f => f.roomId === "left" && f.wallId !== "split");

    expect(updatedLeftSplit.overrideMaterialId).toBe("wall-grille-1");
    expect(updatedLeftSplit.materialId).toBe("wall-grille-1");
    expect(updatedRightSplit.materialId).toBe("wall-wood-1");
    expect(updatedLeftOther.every(f => f.materialId === "wall-tile-1")).toBe(true);
  });

  it("不认识的单面墙材质回退到整间房材质", () => {
    const d = plan();
    const target = finishes(d).find(f => f.roomId === "left" && f.wallId === "split")!;
    d.rooms.left.wallFaceMaterials = { [target.faceKey!]: "wall-unknown-future" };
    const updated = finishes(d).find(f => f.roomId === "left" && f.wallId === "split")!;
    expect(updated.overrideMaterialId).toBeNull();
    expect(updated.materialId).toBe("wall-tile-1");
  });
});
