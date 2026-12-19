import type { components } from "@tonycc/api-client";
import { describe, expect, it } from "vitest";
import { composePlanLayout, withoutFurniture } from "./compose";
import { createLayoutDraft } from "./draft";
import { isWallMounted } from "./internal/floor-items";
import { importStructure } from "./internal/import";
import { defaultLayout } from "./internal/layout";
import { furniture } from "./internal/layout-candidates";
import { clone, type Document, type Furniture } from "./internal/model";
import { regions } from "./internal/projection";
import { addWallDecor } from "./internal/wall-decor-layout";
import { wallFaces, wallMountIssues } from "./internal/wall-mount";

type Snapshot = components["schemas"]["StructureSnapshot"];
const SNAPSHOT_ID = "00000000-0000-4000-8000-000000000001";

function loop(points: number[][]) {
  return { curves: points.map(([x, y], i) => ({ p0: { x, y }, p1: { x: points[(i + 1) % points.length][0], y: points[(i + 1) % points.length][1] } })) };
}

/** 并排的矩形房间，墙厚 200；每间净尺寸为 [宽 - 200, 深 - 200]。 */
function plan(rooms: { type: string; width: number; depth: number }[]): Snapshot {
  let x = 0;
  const parts = rooms.map(({ type, width, depth }, i) => {
    const left = x; x += width;
    return {
      room: { id: `r${i}`, roomName: type, roomType: type, roomContour: loop([[left + 100, 100], [x - 100, 100], [x - 100, depth - 100], [left + 100, depth - 100]]) },
      walls: loop([[left, 0], [x, 0], [x, depth], [left, depth]]).curves.filter((_, side) => i === 0 || side !== 3),
    };
  });
  return {
    id: SNAPSHOT_ID, floor_plan_snapshot_id: "00000000-0000-4000-8000-000000000002",
    rooms: parts.map((p) => p.room),
    walls: parts.flatMap((p) => p.walls).map((location, i) => ({ id: `w${i}`, location, thickness: 200 })),
    openings: [], element_mesh_summary: [],
  } as unknown as Snapshot;
}
const empty = (snapshot: Snapshot): Document => withoutFurniture(importStructure(snapshot, "plan-1", "户型").document);
const single = (type: string, width = 6000, depth = 5000) => empty(plan([{ type, width, depth }]));
const decor = (d: Document) => Object.entries(d.furniture).filter(([, f]) => isWallMounted(f));
const floor = (d: Document) => Object.entries(d.furniture).filter(([, f]) => !isWallMounted(f));
const issues = (d: Document) => wallMountIssues(d, wallFaces(d, regions(d)));

/** 只验证规则本身：把锚点放到南墙（内侧面 y=100）后生成。 */
function decorate(type: string, anchor: Furniture, change: (d: Document) => void = () => undefined): Furniture[] {
  const d = single(type);
  d.furniture.anchor = anchor;
  change(d);
  addWallDecor(d, regions(d), []);
  expect(d.furniture.anchor).toEqual(anchor);
  return decor(d).map(([, f]) => f);
}
const against = (category: string, width: number, x = 3000, gap = 10) => furniture(category, [width, 600, 800], x, 100 + gap + 300, 0);
const southWall = (d: Document) => Object.entries(d.walls).find(([, w]) => d.nodes[w.a].y < 1 && d.nodes[w.b].y < 1)!;

describe("automatic wall decor rules", () => {
  it.each([
    ["living", "sofa", 1500, "wall-art", 900],
    ["living_dining", "sofa", 2400, "wall-art", 1200],
    ["bedroom", "bed", 1800, "wall-art", 1080],
    ["bathroom", "washbasin", 600, "wall-mirror", 600],
    ["bathroom", "vanity", 1000, "wall-mirror", 800],
  ])("%s: centers decor above the %s (%i mm)", (type, category, width, expected, size) => {
    const [item, ...rest] = decorate(type, against(category, width));
    expect(rest).toEqual([]);
    const mirror = expected === "wall-mirror";
    expect(item).toMatchObject({ categoryId: expected, presetId: `${expected}-1`, origin: "auto", locked: false, width: size, depth: mirror ? 30 : 40,
      x: 3000, y: mirror ? 115 : 120, rotation: 0, elevation: mirror ? 1100 : 1300 });
  });

  it("skips anchors without a solid wall behind them", () => {
    expect(decorate("living", against("sofa", 2000, 3000, 200))).toEqual([]);
    expect(decorate("living", { ...against("sofa", 2000), rotation: 180 })).toEqual([]);
    expect(decorate("living", against("sofa", 2000), (d) => { southWall(d)[1].structure = "virtual"; })).toEqual([]);
  });

  it("skips instead of shifting when the centered position does not fit", () => {
    const opening = (kind: "window" | "swing_door", sill: number, head: number, offset = 3000) => (d: Document) => {
      d.openings.o = { wallId: southWall(d)[0], offset, width: 900, sill, head, kind };
    };
    expect(decorate("living", against("sofa", 2000), opening("window", 900, 2200))).toEqual([]);
    expect(decorate("living", against("sofa", 2000), opening("swing_door", 0, 2100, 3900))).toEqual([]);
    expect(decorate("living", against("sofa", 2000), opening("window", 400, 1200))).toHaveLength(1);
    expect(decorate("living", against("sofa", 2000, 500))).toEqual([]);
    expect(decorate("living", against("sofa", 2000), (d) => { southWall(d)[1].top = 1500; })).toEqual([]);
    expect(decorate("living", against("sofa", 2000), (d) => { Object.values(d.rooms)[0].ceilingHeight = 1800; })).toEqual([]);
  });

  it("skips decor that would run into a low beam", () => {
    const beam = (bottom: number, y = 100) => (d: Document) => {
      d.structuralElements.b = { kind: "beam", polygon: [{ x: 0, y }, { x: 6000, y }, { x: 6000, y: y + 300 }, { x: 0, y: y + 300 }], bottom, top: 2800 };
    };
    // 画顶离地 1900：刚好相接不算冲突。
    expect(decorate("living", against("sofa", 2000), beam(1900))).toHaveLength(1);
    expect(decorate("living", against("sofa", 2000), beam(1899))).toEqual([]);
    expect(decorate("living", against("sofa", 2000), beam(1500, 2000))).toHaveLength(1);
    // 墙内的梁与墙面齐平，取整后略微凸出时不算相碰；真正伸进房间的仍算。
    expect(decorate("living", against("sofa", 2000), beam(1500, -199.99))).toHaveLength(1);
    expect(decorate("living", against("sofa", 2000), beam(1500, -190))).toEqual([]);
    const raised = (d: Document) => { beam(1950)(d); Object.values(d.rooms)[0].floorElevation = 100; };
    expect(decorate("living", against("sofa", 2000), raised)).toEqual([]);
  });

  it("ignores other room types and anchors", () => {
    expect(decorate("study", against("sofa", 2000))).toEqual([]);
    expect(decorate("bedroom", against("sofa", 2000))).toEqual([]);
  });
});

describe("automatic wall decor in layouts", () => {
  const home = () => empty(plan([{ type: "living", width: 6000, depth: 5000 }, { type: "bedroom", width: 4500, depth: 5000 }, { type: "bathroom", width: 2800, depth: 3000 }]));

  it("decorates each room once without changing floor furniture, deterministically", () => {
    const result = defaultLayout(home());
    expect(decor(result.document).map(([, f]) => f.categoryId).sort()).toEqual(["wall-art", "wall-art", "wall-mirror"]);
    expect(issues(result.document)).toEqual([]);
    expect(defaultLayout(home())).toEqual(result);
    // 有了墙饰的结果再次布局保持不变。
    expect(defaultLayout(result.document).document).toEqual(result.document);
  });

  it("only decorates the requested room", () => {
    const d = home(), bedroom = regions(d).find((r) => r.room.type === "bedroom")!;
    const placed = decor(composePlanLayout(d, null, { only: bedroom.id }).document);
    expect(placed.map(([id]) => id)).toEqual([`auto-${bedroom.id}-wall-art`]);
  });

  it("leaves rooms that already have furniture or decor alone", () => {
    const full = defaultLayout(single("living")).document;
    const bare = clone(full);
    for (const [id] of decor(bare)) delete bare.furniture[id];
    expect(defaultLayout(bare).document).toEqual(bare);

    const shelf: Furniture = { ...furniture("wall-shelf", [800, 250, 40], 125 + 100, 2500, 270), origin: "user", elevation: 1500 };
    const input = single("living");
    input.furniture.shelf = shelf;
    const result = defaultLayout(input).document;
    expect(decor(result)).toEqual([["shelf", shelf]]);
    expect(floor(result)).toEqual(floor(full));
  });

  it("keeps saved plans unchanged and does not bring back removed decor", () => {
    const open = (saved: ReturnType<typeof draft.seed> | null) => createLayoutDraft({
      snapshot: plan([{ type: "living", width: 6000, depth: 5000 }]), planId: "plan-1", name: "户型", saved, version: saved ? 1 : null, structureSnapshotId: SNAPSHOT_ID,
    });
    const draft = createLayoutDraft({ snapshot: plan([{ type: "living", width: 6000, depth: 5000 }]), planId: "plan-1", name: "户型", saved: null, version: null, structureSnapshotId: SNAPSHOT_ID });
    expect(draft.wallMountIssues()).toEqual([]);
    const [[id]] = decor(draft.document);
    expect(open(draft.seed()).document.furniture).toEqual(draft.document.furniture);
    draft.remove(id);
    expect(decor(draft.document)).toEqual([]);
    expect(decor(open(draft.seed()).document)).toEqual([]);
    expect(decor(draft.commitPreview().preview)).toEqual([]);
  });
});
