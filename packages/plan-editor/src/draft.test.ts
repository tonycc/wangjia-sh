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
    openings: [],
    element_mesh_summary: [],
  };
}

function open(saved: components["schemas"]["PlanLayoutSeed"] | null = null, version: number | null = null) {
  return createLayoutDraft({
    snapshot: twoBedroomSnapshot(),
    planId: "plan-1",
    name: "两居",
    saved,
    version,
    structureSnapshotId: "00000000-0000-4000-8000-000000000001",
  });
}

function idsIn(draft: ReturnType<typeof open>, point: { x: number; y: number }) {
  const roomId = draft.roomAt(point);
  return Object.entries(draft.document.furniture)
    .filter(([, item]) => draft.roomAt(item) === roomId)
    .map(([id]) => id);
}

describe("LayoutDraft", () => {
  it("captures a whole room on the first edit and leaves the other room automatic", () => {
    const draft = open();
    expect(draft.seed().furniture).toEqual({});
    const leftIds = idsIn(draft, { x: 3000, y: 3000 });
    const rightIds = idsIn(draft, { x: 9000, y: 3000 });
    expect(leftIds.length).toBeGreaterThan(0);
    expect(rightIds.length).toBeGreaterThan(0);

    const moved = draft.document.furniture[leftIds[0]];
    const beforeX = moved.x;
    draft.move(leftIds[0], beforeX + 30, moved.y);
    const seeded = draft.seed().furniture;

    expect(Object.keys(seeded).sort()).toEqual([...leftIds].sort());
    expect(seeded[leftIds[0]].origin).toBe("user");
    expect(seeded[leftIds[0]].x).toBe(beforeX + 30);
    for (const id of rightIds) expect(seeded[id]).toBeUndefined();
    for (const id of leftIds.slice(1)) expect(seeded[id].origin).toBe("auto");
  });

  it("keeps a saved room and refills a room after its last piece is removed", () => {
    const piece = {
      categoryId: "bed",
      presetId: "bed-1",
      x: 3000,
      y: 3000,
      rotation: 0,
      width: 1500,
      depth: 2000,
      height: 900,
      locked: false,
      origin: "auto" as const,
    };
    const draft = open({
      schemaVersion: 1,
      catalogVersion: "1",
      generatorVersion: "1",
      furniture: { "seed-left": piece },
    }, 4);

    expect(draft.version).toBe(4);
    expect(draft.seedDisposition).toBe("applied");
    expect(draft.document.furniture["seed-left"]).toEqual(piece);
    expect(idsIn(draft, { x: 3000, y: 3000 })).toEqual(["seed-left"]);
    expect(idsIn(draft, { x: 9000, y: 3000 }).every((id) => draft.seed().furniture[id] === undefined)).toBe(true);

    draft.remove("seed-left");

    expect(draft.seed().furniture["seed-left"]).toBeUndefined();
    expect(draft.seed().furniture).toEqual({});
    expect(idsIn(draft, { x: 3000, y: 3000 }).length).toBeGreaterThan(0);
    expect(idsIn(draft, { x: 3000, y: 3000 })).not.toContain("seed-left");
  });

  it("commitPreview does not change the canvas", () => {
    const draft = open();
    const leftIds = idsIn(draft, { x: 3000, y: 3000 });
    draft.rotate(leftIds[0], 90);
    const before = JSON.stringify(draft.document);
    const committed = draft.commitPreview();

    expect(JSON.stringify(draft.document)).toBe(before);
    expect(committed.seed.furniture[leftIds[0]].rotation).toBe(draft.document.furniture[leftIds[0]].rotation);
    expect(committed.preview.furniture[leftIds[0]].rotation).toBe(draft.document.furniture[leftIds[0]].rotation);
  });

  it("refills a room after its only piece is dragged into the other room", () => {
    const draft = open({
      schemaVersion: 1,
      catalogVersion: "1",
      generatorVersion: "1",
      furniture: {
        "seed-left": {
          categoryId: "bed",
          presetId: "bed-1",
          x: 3000,
          y: 3000,
          rotation: 0,
          width: 1500,
          depth: 2000,
          height: 900,
          locked: false,
          origin: "auto",
        },
      },
    }, 1);
    const rightBefore = idsIn(draft, { x: 9000, y: 3000 });

    draft.move("seed-left", 9000, 3000);

    const seeded = draft.seed().furniture;
    expect(seeded["seed-left"].x).toBe(9000);
    expect(seeded["seed-left"].origin).toBe("user");
    for (const id of rightBefore) expect(seeded[id]).toBeDefined();
    const refilled = idsIn(draft, { x: 3000, y: 3000 });
    expect(refilled.length).toBeGreaterThan(0);
    expect(refilled.every((id) => seeded[id] === undefined)).toBe(true);
  });
});
