import type { components } from "@tonycc/api-client";
import { describe, expect, it } from "vitest";
import { composeWithSeedDisposition, withoutFurniture } from "./compose";
import { createLayoutDraft } from "./draft";
import { analyzeCirculation } from "./internal/circulation";
import { clearsFloor, isWallMounted } from "./internal/floor-items";
import { importStructure } from "./internal/import";
import { defaultLayout } from "./internal/layout";
import { layoutQuality } from "./internal/layout-quality";
import { placementChecker, doorZones } from "./internal/layout-space";
import { clone, type Document, type Furniture } from "./internal/model";
import { furnitureSurfaces, regions } from "./internal/projection";

type Snapshot = components["schemas"]["StructureSnapshot"];
const SNAPSHOT_ID = "00000000-0000-4000-8000-000000000001";

function loop(points: number[][]) {
  return { curves: points.map(([x, y], i) => ({ p0: { x, y }, p1: { x: points[(i + 1) % points.length][0], y: points[(i + 1) % points.length][1] } })) };
}

// 一间 6×5 m 卧室，南墙中部一扇入户门。
const snapshot = {
  id: SNAPSHOT_ID,
  floor_plan_snapshot_id: "00000000-0000-4000-8000-000000000002",
  rooms: [{ id: "bed", roomName: "卧室", roomType: "bedroom", roomContour: loop([[100, 100], [5900, 100], [5900, 4900], [100, 4900]]) }],
  walls: loop([[0, 0], [6000, 0], [6000, 5000], [0, 5000]]).curves.map((location, i) => ({ id: `w${i}`, location, thickness: 200 })),
  openings: [],
  element_mesh_summary: [],
} as unknown as Snapshot;

function bedroom(): Document {
  const d = importStructure(snapshot, "plan-1", "卧室").document;
  const south = Object.entries(d.walls).find(([, w]) => d.nodes[w.a].y < 1 && d.nodes[w.b].y < 1)!;
  d.openings.door = { wallId: south[0], offset: 3000, width: 900, sill: 0, head: 2100, kind: "swing_door" };
  return withoutFurniture(d);
}

function piece(categoryId: string, x: number, y: number, size: [number, number, number], elevation?: number): Furniture {
  return { categoryId, presetId: `${categoryId}-1`, x, y, rotation: 0, width: size[0], depth: size[1], height: size[2], locked: false, origin: "user", ...(elevation === undefined ? {} : { elevation }) };
}

// 正对入户门悬挂的置物架：若按落地家具处理，会占门区并挡住入口。
const shelf = () => piece("wall-shelf", 3000, 225, [1000, 250, 40], 1500);
const floorItems = (d: Document) => Object.entries(d.furniture).filter(([, f]) => !isWallMounted(f));

describe("wall-mounted furniture", () => {
  it("is derived from the catalog mounting mode", () => {
    for (const categoryId of ["wall-art", "wall-mirror", "wall-tv", "wall-shelf", "wall-lamp"]) {
      expect(isWallMounted({ categoryId })).toBe(true);
      expect(clearsFloor({ categoryId })).toBe(true);
    }
    for (const categoryId of ["sofa", "curtain", "rug", "unknown", "constructor"]) expect(isWallMounted({ categoryId })).toBe(false);
  });

  it("does not affect circulation, door zones or floor collisions", () => {
    const d = defaultLayout(bedroom()).document, before = analyzeCirculation(d);
    const decorated = clone(d);
    decorated.furniture.shelf = shelf();
    const after = analyzeCirculation(decorated);
    expect([...after.checks.values()]).toEqual([...before.checks.values()]);
    expect(after.house).toEqual(before.house);

    const room = regions(d)[0], check = placementChecker(d, room, doorZones(d));
    expect(check(shelf(), Object.values(d.furniture))).toBe(true);
    for (const [id, f] of Object.entries(d.furniture)) {
      const others = Object.entries(d.furniture).filter(([key]) => key !== id).map(([, o]) => o);
      expect(check(f, [...others, { ...shelf(), x: f.x, y: f.y }])).toBe(check(f, others));
    }
    // 同样位置的落地柜仍会被拦下，说明门区确实覆盖了这里。
    expect(check({ ...shelf(), categoryId: "storage-cabinet", elevation: undefined }, [])).toBe(false);
  });

  it("still furnishes a room that only has wall decor, and keeps the decor untouched", () => {
    const plain = defaultLayout(bedroom()).document;
    const input = bedroom() as Document;
    input.furniture.shelf = shelf();
    const result = defaultLayout(input).document;
    expect(result.furniture.shelf).toEqual(shelf());
    expect(floorItems(result)).toEqual(floorItems(plain));
    expect(floorItems(result).some(([, f]) => f.categoryId === "bed")).toBe(true);
  });

  it("ignores decor in layout quality metrics", () => {
    const d = defaultLayout(bedroom()).document, wardrobe = Object.values(d.furniture).find((f) => f.categoryId === "wardrobe")!;
    const decorated = clone(d);
    decorated.furniture.art = { ...wardrobe, categoryId: "wall-art", elevation: 1300 };
    expect(layoutQuality(decorated)).toEqual(layoutQuality(d));
  });

  it("raises 3D surfaces by elevation above the room floor", () => {
    const d = bedroom() as Document;
    for (const room of Object.values(d.rooms)) room.floorElevation = 100;
    d.furniture = { shelf: shelf(), cabinet: piece("storage-cabinet", 3000, 4000, [800, 450, 1800]) };
    const surfaces = Object.fromEntries(furnitureSurfaces(d).map((s) => [s.id, [s.bottom, s.top]]));
    expect(surfaces).toEqual({ "shelf-body": [1600, 1640], "cabinet-body": [100, 1900] });
  });

  it("keeps decor and refills floor furniture after the last floor piece is removed", () => {
    const saved = { schemaVersion: 1 as const, catalogVersion: "1", generatorVersion: "1", furniture: { bed: piece("bed", 3000, 3900, [1500, 2000, 900]), shelf: shelf() } };
    const draft = createLayoutDraft({ snapshot, planId: "plan-1", name: "卧室", saved, version: 1, structureSnapshotId: SNAPSHOT_ID });
    expect(Object.keys(draft.document.furniture).sort()).toEqual(["bed", "shelf"]);
    draft.remove("shelf");
    expect(Object.keys(draft.document.furniture)).toEqual(["bed"]);

    const again = createLayoutDraft({ snapshot, planId: "plan-1", name: "卧室", saved, version: 1, structureSnapshotId: SNAPSHOT_ID });
    again.remove("bed");
    expect(again.document.furniture.shelf).toEqual(shelf());
    expect(floorItems(again.document).length).toBeGreaterThan(0);
    expect(again.seed().furniture.shelf.elevation).toBe(1500);
  });

  it("round-trips elevation through a saved seed", () => {
    const seed = { schemaVersion: 1 as const, catalogVersion: "1", generatorVersion: "1", furniture: { shelf: shelf() } };
    const result = composeWithSeedDisposition(withoutFurniture(bedroom()), seed);
    expect(result.seedDisposition).toBe("applied");
    expect(result.document.furniture.shelf).toEqual(shelf());
  });
});
