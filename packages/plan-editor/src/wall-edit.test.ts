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
});
