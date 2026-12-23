import type { components } from "@tonycc/api-client";
import { describe, expect, it } from "vitest";
import { createLayoutDraft } from "./draft";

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
        roomName: "左卧",
        roomType: "bedroom",
        roomContour: loop([[100, 100], [5900, 100], [5900, 5900], [100, 5900]]),
      },
      {
        id: "right",
        roomName: "右卧",
        roomType: "bedroom",
        roomContour: loop([[6100, 100], [11900, 100], [11900, 5900], [6100, 5900]]),
      },
    ],
    walls: [
      ...walls([[0, 0], [12000, 0], [12000, 6000], [0, 6000]], "outline"),
      { id: "split", location: { p0: { x: 6000, y: 0 }, p1: { x: 6000, y: 6000 } }, thickness: 200 },
    ],
    openings: [
      {
        id: "door-split",
        tp: "door",
        hostIds: ["split"],
        location: { p0: { x: 6000, y: 2550 }, p1: { x: 6000, y: 3450 } },
        width: 900,
      },
    ],
    element_mesh_summary: [],
  };
}

function open(saved: components["schemas"]["PlanLayoutSeed"] | null = null) {
  return createLayoutDraft({
    snapshot: twoBedroomSnapshot(),
    planId: "plan-1",
    name: "两居",
    saved,
    version: saved ? 1 : null,
    structureSnapshotId: "00000000-0000-4000-8000-000000000001",
  });
}

describe("Wall editing in LayoutDraft", () => {
  it("splits a room with a new partition wall, reconciles rooms, and supports undo", () => {
    const draft = open();
    expect(Object.keys(draft.document.rooms)).toHaveLength(2);
    expect(draft.structureModified).toBe(false);

    // 长度不足 100mm 的墙应拒绝
    expect(draft.addWall({ x: 3000, y: 0 }, { x: 3050, y: 0 })).toBeNull();

    // 在左卧中间 x=3000 加一道南北向隔断墙
    const wallId = draft.addWall(
      { x: 3000, y: 0 },
      { x: 3000, y: 6000 },
      { thickness: 120, structure: "partition", top: 2900 },
    );
    expect(wallId).toBeTruthy();
    expect(draft.structureModified).toBe(true);
    expect(Object.keys(draft.document.rooms)).toHaveLength(3);
    expect(draft.document.walls[wallId!].thickness).toBe(120);
    expect(draft.document.walls[wallId!].top).toBe(2900);

    // 两侧都可识别到独立房间
    const rA = draft.roomAt({ x: 1500, y: 3000 });
    const rB = draft.roomAt({ x: 4500, y: 3000 });
    expect(rA).toBeTruthy();
    expect(rB).toBeTruthy();
    expect(rA).not.toBe(rB);

    // 撤销恢复为 2 个房间
    expect(draft.canUndo()).toBe(true);
    expect(draft.undo()).toBe(true);
    expect(Object.keys(draft.document.rooms)).toHaveLength(2);
    expect(draft.structureModified).toBe(false);
  });

  it("removes a wall, cascades its openings, and merges the adjacent rooms", () => {
    const draft = open();
    const splitId = draft.wallAt({ x: 6000, y: 3000 });
    expect(splitId).toBeTruthy();
    expect(draft.wallOpenings(splitId!).length).toBeGreaterThan(0);

    expect(draft.removeWall(splitId!)).toBe(true);
    expect(draft.wallAt({ x: 6000, y: 3000 })).toBeNull();
    expect(Object.keys(draft.document.openings)).toHaveLength(0);
    expect(Object.keys(draft.document.rooms)).toHaveLength(1);
    expect(draft.roomAt({ x: 3000, y: 3000 })).toBe(draft.roomAt({ x: 9000, y: 3000 }));
  });

  it("updates wall thickness, height, and toggles partition <-> virtual cleanly", () => {
    const draft = open();
    const splitId = draft.wallAt({ x: 6000, y: 1000 })!;

    const virtualId = draft.updateWall(splitId, { structure: "virtual" });
    expect(virtualId).toBeTruthy();
    expect(draft.document.walls[virtualId!].structure).toBe("virtual");
    expect(draft.document.walls[virtualId!].thickness).toBe(0);
    expect(Object.keys(draft.document.openings)).toHaveLength(0);

    // 切回实体隔断墙时自动恢复有效厚度，并可调高
    const solidId = draft.updateWall(virtualId!, { structure: "partition", thickness: 180, top: 3100 });
    expect(solidId).toBeTruthy();
    expect(draft.document.walls[solidId!].structure).toBe("partition");
    expect(draft.document.walls[solidId!].thickness).toBe(180);
    expect(draft.document.walls[solidId!].top).toBe(3100);
  });

  it("snaps wall points to nodes, wall projections, ortho angles, and grid", () => {
    const draft = open();
    // 吸附到已有节点 (6000, 0)
    const nodeSnap = draft.snapWallPoint({ x: 6040, y: 30 });
    expect(nodeSnap.kind).toBe("node");
    expect(nodeSnap.point).toEqual({ x: 6000, y: 0 });

    // 吸附到墙面垂足 (6000, 2000)
    const wallSnap = draft.snapWallPoint({ x: 6050, y: 2012 });
    expect(wallSnap.kind).toBe("wall");
    expect(wallSnap.point.x).toBe(6000);

    // 相对起点锁水平正交
    const orthoSnap = draft.snapWallPoint({ x: 3010, y: 1540 }, { x: 1500, y: 1500 });
    expect(orthoSnap.kind).toBe("ortho");
    expect(orthoSnap.point).toEqual({ x: 3000, y: 1500 });
  });

  it("round-trips wall edits through seed().structure and createLayoutDraft", () => {
    const draft = open();
    const newWallId = draft.addWall(
      { x: 3000, y: 0 },
      { x: 3000, y: 6000 },
      { thickness: 150, structure: "partition" },
    );
    expect(newWallId).toBeTruthy();

    const savedSeed = draft.seed();
    expect(savedSeed.structure).toBeDefined();
    expect(Object.keys(savedSeed.structure!.rooms)).toHaveLength(3);

    const reopened = open(savedSeed);
    expect(reopened.structureModified).toBe(true);
    expect(Object.keys(reopened.document.rooms)).toHaveLength(3);
    const hit = reopened.wallAt({ x: 3000, y: 3000 });
    expect(hit).toBeTruthy();
    expect(reopened.document.walls[hit!].thickness).toBe(150);
  });

  it("改墙后保留房间材质，拆出的空间用默认；逐步撤销", () => {
    const draft = open();
    const room = draft.roomAt({ x: 1000, y: 3000 })!;
    draft.setRoomWall(room, "wall-tile-1");
    draft.addWall({ x: 2000, y: 0 }, { x: 2000, y: 6000 }, { thickness: 150, structure: "partition" });
    const kept = [1000, 4500].map((x) => draft.roomAt({ x, y: 3000 })!);
    expect(kept).toContain(room);
    const added = kept.find((id) => id !== room)!;
    expect(draft.document.rooms[room].wallMaterialId).toBe("wall-tile-1");
    expect(draft.document.rooms[added]).not.toHaveProperty("wallMaterialId");

    draft.setRoomWall(added, "wall-paint-gray");
    const reopened = open(draft.seed());
    expect(reopened.document.rooms[room].wallMaterialId).toBe("wall-tile-1");
    expect(reopened.document.rooms[added].wallMaterialId).toBe("wall-paint-gray");
    reopened.setRoomWall(added, null);
    expect(open(reopened.seed()).document.rooms[added]).not.toHaveProperty("wallMaterialId");

    // 先还原材质，再还原改墙
    draft.setRoomWall(room, null);
    expect(draft.undo()).toBe(true);
    expect(draft.document.rooms[room].wallMaterialId).toBe("wall-tile-1");
    expect(draft.undo()).toBe(true);
    expect(draft.document.rooms[added]).not.toHaveProperty("wallMaterialId");
    expect(draft.undo()).toBe(true);
    expect(draft.document.rooms).not.toHaveProperty(added);
    expect(draft.document.rooms[room].wallMaterialId).toBe("wall-tile-1");
    expect(draft.seed().structure).toBeUndefined();
  });

  it("撤销拆墙后，合并掉的房间恢复合并前的材质", () => {
    const draft = open();
    const left = draft.roomAt({ x: 1000, y: 3000 })!, right = draft.roomAt({ x: 9000, y: 3000 })!;
    draft.setRoomWall(left, "wall-tile-1");
    draft.setRoomWall(right, "wall-paper-1");
    const split = draft.wallAt({ x: 6000, y: 3000 })!;
    expect(draft.updateWall(split, { thickness: 240 })).toBeTruthy();
    expect(draft.removeWall(draft.wallAt({ x: 6000, y: 3000 })!)).toBe(true);
    const [merged] = Object.keys(draft.document.rooms);
    const gone = merged === left ? right : left;
    draft.setRoomWall(merged, "wall-wood-1");
    draft.undo();
    expect(draft.document.rooms[merged].wallMaterialId).toBe(merged === left ? "wall-tile-1" : "wall-paper-1");
    draft.undo();
    expect(draft.document.rooms[left].wallMaterialId).toBe("wall-tile-1");
    expect(draft.document.rooms[right].wallMaterialId).toBe("wall-paper-1");
    expect(draft.document.rooms).toHaveProperty(gone);
  });

  it("moves a T-junction interior wall along its normal, shifts attached door, updates rooms, and supports undo", () => {
    const draft = open();
    const splitId = draft.wallAt({ x: 6000, y: 3000 })!;
    const splitWall = draft.document.walls[splitId];
    const origA = draft.document.nodes[splitWall.a];
    const origB = draft.document.nodes[splitWall.b];
    // 根据方向计算向 +x 移动 1000mm 所需的法向符号
    const ny = origB.y - origA.y;
    const offsetForPlusX = ny > 0 ? -1000 : 1000;

    const movedId = draft.moveWall(splitId, offsetForPlusX);
    expect(movedId).toBeTruthy();
    expect(draft.structureModified).toBe(true);
    // 原位置 x=6000 已无墙，新位置 x=7000 处命中移动后的墙
    expect(draft.wallAt({ x: 6000, y: 3000 })).toBeNull();
    const hitNew = draft.wallAt({ x: 7000, y: 3000 });
    expect(hitNew).toBeTruthy();
    // 门洞仍附着在移动后的墙上
    expect(draft.wallOpenings(hitNew!).length).toBeGreaterThan(0);
    // 房间仍为 2 间，且 (6500, 3000) 已归属左卧
    expect(Object.keys(draft.document.rooms)).toHaveLength(2);
    expect(draft.roomAt({ x: 6500, y: 3000 })).toBe(draft.roomAt({ x: 2000, y: 3000 }));

    // 越界拖动超过隔壁房间（如移动 6500mm）应被拒绝
    expect(draft.moveWall(hitNew!, offsetForPlusX * 7)).toBeNull();

    // 撤销恢复回 x=6000
    expect(draft.undo()).toBe(true);
    expect(draft.wallAt({ x: 6000, y: 3000 })).toBeTruthy();
  });

  it("splits collinear neighbor nodes cleanly when moving a segmented outer wall", () => {
    const draft = open();
    // 南外墙左段 (0,0)->(6000,0) 与右段 (6000,0)->(12000,0) 共线
    const southLeftId = draft.wallAt({ x: 3000, y: 0 })!;
    const movedId = draft.moveWall(southLeftId, -500);
    expect(movedId).toBeTruthy();
    // 右段南外墙仍应保持水平 y=0（没有被拉斜）
    const southRightId = draft.wallAt({ x: 9000, y: 0 });
    expect(southRightId).toBeTruthy();
    const sr = draft.document.walls[southRightId!];
    expect(draft.document.nodes[sr.a].y).toBe(0);
    expect(draft.document.nodes[sr.b].y).toBe(0);
    // 房间仍保持闭合（2 个房间）
    expect(Object.keys(draft.document.rooms)).toHaveLength(2);
  });

  it("moves a wall endpoint and supports undo", () => {
    const draft = open();
    const stubId = draft.addWall({ x: 1500, y: 1500 }, { x: 1500, y: 3500 }, { thickness: 120 })!;
    const movedId = draft.moveWallEndpoint(stubId, "b", { x: 1500, y: 4500 });
    expect(movedId).toBeTruthy();
    const updated = draft.document.walls[movedId!];
    const len = Math.hypot(
      draft.document.nodes[updated.b].x - draft.document.nodes[updated.a].x,
      draft.document.nodes[updated.b].y - draft.document.nodes[updated.a].y,
    );
    expect(Math.round(len)).toBe(3000);
    expect(draft.undo()).toBe(true);
  });
});
