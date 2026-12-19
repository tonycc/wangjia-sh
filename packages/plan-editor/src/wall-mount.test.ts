import type { components } from "@tonycc/api-client";
import { describe, expect, it } from "vitest";
import { createLayoutDraft, type LayoutDraft } from "./draft";
import { isWallMounted } from "./internal/floor-items";

type Snapshot = components["schemas"]["StructureSnapshot"];
type Seed = components["schemas"]["PlanLayoutSeed"];
const SNAPSHOT_ID = "00000000-0000-4000-8000-000000000001";

function loop(points: number[][]) {
  return { curves: points.map(([x, y], i) => ({ p0: { x, y }, p1: { x: points[(i + 1) % points.length][0], y: points[(i + 1) % points.length][1] } })) };
}
const outline = (points: number[][]) => loop(points).curves.map((location, i) => ({ id: `w${i}`, location, thickness: 200 }));

// 左右两间卧室，中间隔墙 x=6000；南侧外墙在隔墙处断成两段。
const twoRooms = {
  id: SNAPSHOT_ID,
  floor_plan_snapshot_id: "00000000-0000-4000-8000-000000000002",
  rooms: [
    { id: "left", roomName: "左卧", roomType: "bedroom", roomContour: loop([[100, 100], [5900, 100], [5900, 5900], [100, 5900]]) },
    { id: "right", roomName: "右卧", roomType: "bedroom", roomContour: loop([[6100, 100], [11900, 100], [11900, 5900], [6100, 5900]]) },
  ],
  walls: [...outline([[0, 0], [12000, 0], [12000, 6000], [0, 6000]]), { id: "split", location: { p0: { x: 6000, y: 0 }, p1: { x: 6000, y: 6000 } }, thickness: 200 }],
  openings: [],
  element_mesh_summary: [],
} as unknown as Snapshot;

// 斜边从 (6000,0) 到 (4000,5000) 的梯形房间。
const slanted = {
  ...twoRooms,
  rooms: [{ id: "room", roomName: "卧室", roomType: "bedroom", roomContour: loop([[100, 100], [5850, 100], [3930, 4900], [100, 4900]]) }],
  walls: outline([[0, 0], [6000, 0], [4000, 5000], [0, 5000]]),
} as unknown as Snapshot;

function open(snapshot: Snapshot = twoRooms, saved: Seed | null = null): LayoutDraft {
  const draft = createLayoutDraft({ snapshot, planId: "plan-1", name: "户型", saved, version: null, structureSnapshotId: SNAPSHOT_ID });
  if (!saved) for (const id of Object.keys(draft.document.furniture)) delete draft.document.furniture[id];
  return draft;
}
const item = (draft: LayoutDraft, id: string) => draft.document.furniture[id];
const kinds = (draft: LayoutDraft, id?: string) =>
  draft.wallMountIssues().filter((issue) => !id || issue.furnitureId === id).map((issue) => issue.kind);

describe("wall mounting", () => {
  it("snaps to the nearest solid wall, faces the room and writes the default elevation", () => {
    const draft = open();
    // 南墙内侧面 y=100。
    const south = draft.add("wall-art", { x: 3000, y: 350 })!;
    expect(item(draft, south)).toMatchObject({ x: 3000, y: 120, rotation: 0, width: 900, depth: 40, elevation: 1300 });
    const north = draft.add("wall-tv", { x: 3000, y: 5800 })!;
    expect(item(draft, north)).toMatchObject({ y: 5870, rotation: 180, elevation: 900 });
    // 隔墙两侧各自贴向自己的房间。
    const left = draft.add("wall-mirror", { x: 5800, y: 3000 })!, right = draft.add("wall-mirror", { x: 6200, y: 3000 })!;
    expect(item(draft, left)).toMatchObject({ x: 5885, rotation: 90 });
    expect(item(draft, right)).toMatchObject({ x: 6115, rotation: 270 });
    expect(kinds(draft)).toEqual([]);
    expect(draft.add("sofa", { x: 3000, y: 3000 })).toBeTruthy();
    expect(Object.values(draft.document.furniture).filter((f) => !isWallMounted(f) && f.elevation !== undefined)).toEqual([]);
  });

  it("accepts a click on the wall itself but not away from any room", () => {
    const draft = open();
    const id = draft.add("wall-art", { x: 3000, y: 20 })!;
    expect(item(draft, id)).toMatchObject({ y: 120 });
    expect(draft.add("wall-art", { x: 3000, y: -900 })).toBeNull();
  });

  it("follows slanted walls and stays attached after the seed round-trips", () => {
    const draft = open(slanted);
    const id = draft.add("wall-art", { x: 4850, y: 2500 })!;
    const n = { x: -5 / Math.hypot(2, 5), y: -2 / Math.hypot(2, 5) }, f = item(draft, id);
    expect((f.x - 5000) * n.x + (f.y - 2500) * n.y).toBeCloseTo(120, 1);
    const angle = f.rotation * Math.PI / 180;
    expect(-Math.sin(angle)).toBeCloseTo(n.x, 3);
    expect(Math.cos(angle)).toBeCloseTo(n.y, 3);
    expect(kinds(draft)).toEqual([]);
    const reopened = open(slanted, draft.seed());
    expect(item(reopened, id)).toEqual(f);
    expect(kinds(reopened)).toEqual([]);
  });

  it("reports low beams and keeps copies clear of them", () => {
    const withBeam = { ...twoRooms, element_mesh_summary: [
      { id: "beam", tp: "beam", interval: { s: 1500, e: 2800 }, geomLoop2d: loop([[3500, 100], [4500, 100], [4500, 400], [3500, 400]]) },
    ] } as unknown as Snapshot;
    const draft = open(withBeam);
    const id = draft.add("wall-art", { x: 4000, y: 150 })!;
    expect(kinds(draft)).toEqual(["beam"]);
    draft.setElevation(id, 900);
    expect(kinds(draft)).toEqual([]);
    draft.setElevation(id, 1300);
    draft.move(id, 3000, 120);
    expect(kinds(draft)).toEqual([]);
    const copy = draft.duplicate(id)!;
    expect(item(draft, copy).x).toBe(2100);
    expect(kinds(draft)).toEqual([]);
  });

  it("clamps to the usable wall face, excluding the adjoining walls at corners", () => {
    const draft = open();
    const id = draft.add("wall-art", { x: 400, y: 150 })!;
    expect(item(draft, id).x).toBe(550);
    draft.move(id, 5700, 130);
    expect(item(draft, id)).toMatchObject({ x: 5450, y: 120 });
    // 越过转角后改贴相邻的墙。
    draft.move(id, 5870, 1000);
    expect(item(draft, id)).toMatchObject({ x: 5880, y: 1000, rotation: 90 });
  });

  it("treats collinear walls as one face unless a room boundary separates them", () => {
    const draft = open();
    // 右侧房间外墙在 x=6000 断开；合并两间后同一面南墙连续可用。
    expect(draft.removeWall(draft.wallAt({ x: 6000, y: 3000 })!)).toBe(true);
    const id = draft.add("wall-art", { x: 6000, y: 200 })!;
    expect(item(draft, id).x).toBe(6000);
    expect(kinds(draft)).toEqual([]);
  });

  it("leaves items free away from walls or beside virtual walls and reports them", () => {
    const draft = open();
    const id = draft.add("wall-art", { x: 3000, y: 2500 })!;
    expect(item(draft, id)).toMatchObject({ x: 3000, y: 2500 });
    expect(kinds(draft, id)).toEqual(["detached"]);
    draft.updateWall(draft.wallAt({ x: 6000, y: 3000 })!, { structure: "virtual" });
    draft.move(id, 5900, 3000);
    expect(kinds(draft, id)).toEqual(["detached"]);
    draft.move(id, 3000, 300);
    expect(kinds(draft, id)).toEqual([]);
  });

  it("only scales width, keeps thickness and ignores rotation", () => {
    const draft = open();
    const id = draft.add("wall-art", { x: 3000, y: 200 })!;
    draft.scaleTo(id, 1800, 900);
    expect(item(draft, id)).toMatchObject({ width: 1800, depth: 40, y: 120 });
    draft.scaleTo(id, 10, 10, "free");
    expect(item(draft, id)).toMatchObject({ width: 100, depth: 40 });
    expect(draft.minSize(id)).toEqual({ width: 100, depth: 40 });
    draft.setSize(id, 700, 500, 450);
    expect(item(draft, id)).toMatchObject({ width: 700, depth: 40, height: 450 });
    draft.rotate(id, 90);
    expect(item(draft, id).rotation).toBe(0);
  });

  it("returns to the original spot after widening against the wall end and shrinking back", () => {
    const draft = open();
    const lamp = draft.add("wall-lamp", { x: 200, y: 5800 })!;
    draft.scaleTo(lamp, 2000, 150);
    expect(item(draft, lamp).x).toBe(1100);
    draft.setSize(lamp, 1000, 150);
    expect(item(draft, lamp).x).toBe(600);
    draft.scaleTo(lamp, 200, 150);
    expect(item(draft, lamp).x).toBe(200);
    // 主动移动后以新位置为准。
    draft.scaleTo(lamp, 2000, 150);
    draft.move(lamp, 2500, 5800);
    draft.scaleTo(lamp, 200, 150);
    expect(item(draft, lamp).x).toBe(2500);
  });

  it("drags one edge while the other stays put and stops at the wall end", () => {
    const draft = open();
    const id = draft.add("wall-art", { x: 1500, y: 200 })!;
    const from = { x: 1500, y: 120, width: 900 };
    draft.dragWallEdge(id, 1, 1300, from);
    expect(item(draft, id)).toMatchObject({ x: 1700, y: 120, width: 1300 });
    draft.dragWallEdge(id, -1, 5000, from);
    expect(item(draft, id)).toMatchObject({ x: 1025, width: 1850 });
    draft.dragWallEdge(id, -1, 10, from);
    expect(item(draft, id)).toMatchObject({ x: 1900, width: 100 });
    draft.dragWallEdge(id, -1, 900, from);
    expect(item(draft, id)).toMatchObject({ x: 1500, width: 900 });
    // 朝向相反的北墙：局部 +X 端朝向 x 减小的一侧。
    const north = draft.add("wall-art", { x: 1500, y: 5800 })!;
    draft.dragWallEdge(north, 1, 1300, { x: 1500, y: 5880, width: 900 });
    expect(item(draft, north)).toMatchObject({ x: 1300, y: 5880, width: 1300 });
  });

  it("duplicates into a spot clear of doors and windows", () => {
    const draft = open({ ...twoRooms, openings: [{ id: "door", tp: "door", hostIds: ["w0"], location: { p0: { x: 3500, y: 0 }, p1: { x: 4400, y: 0 } }, width: 900 }] } as unknown as Snapshot);
    const id = draft.add("wall-art", { x: 3000, y: 200 })!;
    expect(item(draft, draft.duplicate(id)!).x).toBe(2100);
    expect(kinds(draft)).toEqual([]);
  });

  it("keeps elevation when replacing or duplicating and resets it on request", () => {
    const draft = open();
    const id = draft.add("wall-art", { x: 3000, y: 200 })!;
    draft.setElevation(id, 1500);
    expect(draft.replace(id, { categoryId: "wall-shelf", width: 1000, depth: 250, height: 40 })).toBe(true);
    expect(item(draft, id)).toMatchObject({ elevation: 1500, y: 225 });
    const copy = draft.duplicate(id)!;
    expect(item(draft, copy)).toMatchObject({ x: 4000, y: 225, elevation: 1500 });
    const third = draft.duplicate(id)!;
    expect(item(draft, third).x).toBe(2000);
    expect(kinds(draft)).toEqual([]);
    draft.setElevation(id);
    expect(item(draft, id).elevation).toBe(1500);
    draft.setElevation(copy, 99999);
    expect(item(draft, copy).elevation).toBe(4000);
    draft.replace(id, { categoryId: "sideboard" });
    expect(item(draft, id)).not.toHaveProperty("elevation");
    draft.replace(id, { categoryId: "wall-tv" });
    expect(item(draft, id).elevation).toBe(900);
  });

  it("reports openings only when both spans overlap, using the wall bottom and floor elevation", () => {
    const draft = open();
    const wallId = draft.wallAt({ x: 3000, y: 0 })!, wall = draft.document.walls[wallId];
    const offset = Math.abs(draft.document.nodes[wall.a].x - 3000);
    draft.document.openings.window = { wallId, offset, width: 1000, sill: 900, head: 1300, kind: "window" };
    // 重新生成文档，使墙面缓存包含新洞口。
    const refreshed = () => { draft.renameRoom(draft.roomAt({ x: 3000, y: 3000 })!, `卧室${Math.random()}`, "bedroom"); };
    refreshed();
    const id = draft.add("wall-art", { x: 3000, y: 200 })!;
    // 窗顶 1300 与画底 1300 仅接触。
    expect(kinds(draft)).toEqual([]);
    draft.setElevation(id, 1200);
    expect(kinds(draft)).toEqual(["opening"]);
    draft.move(id, 3950, 200);
    expect(kinds(draft)).toEqual([]);
    draft.move(id, 3000, 200);
    draft.setElevation(id, 1300);
    draft.document.walls[wallId].bottom = 100;
    refreshed();
    expect(kinds(draft)).toEqual(["opening"]);
    draft.document.rooms[draft.roomAt({ x: 3000, y: 3000 })!].floorElevation = 100;
    refreshed();
    expect(kinds(draft)).toEqual([]);
  });

  it("limits height by the lower of wall top and ceiling, and width by the wall face", () => {
    const draft = open();
    const id = draft.add("wall-art", { x: 3000, y: 200 })!;
    draft.updateWall(draft.wallAt({ x: 3000, y: 0 })!, { top: 1800 });
    expect(kinds(draft)).toEqual(["overflow"]);
    draft.setElevation(id, 1200);
    expect(kinds(draft)).toEqual([]);
    draft.updateWall(draft.wallAt({ x: 3000, y: 0 })!, { top: 5000 });
    draft.setElevation(id, 2300);
    expect(kinds(draft)).toEqual(["overflow"]);
    draft.setElevation(id, 1200);
    draft.scaleTo(id, 8000, 40);
    expect(item(draft, id).x).toBe(3000);
    expect(kinds(draft)).toEqual(["overflow"]);
  });

  it("reports overlap on the same side only", () => {
    const draft = open();
    const a = draft.add("wall-art", { x: 5800, y: 3000 })!;
    draft.add("wall-art", { x: 6200, y: 3000 });
    expect(kinds(draft)).toEqual([]);
    const b = draft.add("wall-lamp", { x: 5800, y: 3300 })!;
    expect(draft.wallMountIssues()).toEqual([{ furnitureId: a, kind: "overlap" }, { furnitureId: b, kind: "overlap" }]);
    draft.setElevation(b, 1900);
    expect(kinds(draft)).toEqual([]);
  });

  it("flags items left behind when their wall moves or is removed", () => {
    const draft = open();
    const id = draft.add("wall-art", { x: 5800, y: 3000 })!;
    expect(draft.moveWall(draft.wallAt({ x: 6000, y: 3000 })!, 500)).toBeTruthy();
    expect(kinds(draft, id)).toEqual(["detached"]);
    draft.undo();
    expect(kinds(draft, id)).toEqual([]);
    draft.removeWall(draft.wallAt({ x: 6000, y: 3000 })!);
    expect(kinds(draft, id)).toEqual(["detached"]);
  });
});

describe("room ids", () => {
  it("never reuses the id of a removed room, within or across sessions", () => {
    const seen = new Set<string>();
    const split = (draft: LayoutDraft) => {
      const before = new Set(Object.keys(draft.document.rooms));
      const wallId = draft.addWall({ x: 2000, y: 0 }, { x: 2000, y: 6000 })!;
      const added = Object.keys(draft.document.rooms).filter((id) => !before.has(id));
      expect(added).toHaveLength(1);
      expect(seen.has(added[0])).toBe(false);
      seen.add(added[0]);
      return wallId;
    };
    const draft = open();
    const wallId = split(draft);
    draft.undo();
    const again = split(draft);
    draft.removeWall(again);
    expect(Object.keys(draft.document.rooms)).toHaveLength(2);
    split(open());
    expect(wallId).toBeTruthy();
    expect(seen.size).toBe(3);
  });
});
