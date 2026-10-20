import { describe, expect, it } from "vitest";
import { composePlanLayout, withoutFurniture } from "./compose";
import { contains } from "./internal/geometry";
import { defaultLayout } from "./internal/layout";
import { emptyDocument, type Furniture } from "./internal/model";
import { regions } from "./internal/projection";
import { normalize } from "./internal/topology";

function twoBedrooms() {
  const d = emptyDocument("seed", "00000000-0000-4000-8000-000000000001", "种子布局");
  [[0, 0], [12000, 0], [12000, 6000], [0, 6000]].forEach(([x, y], i) => {
    d.nodes[`n${i}`] = { x, y };
    d.walls[`w${i}`] = {
      a: `n${i}`,
      b: `n${(i + 1) % 4}`,
      thickness: 200,
      bottom: 0,
      top: 2800,
      structure: "partition",
    };
  });
  d.nodes.a = { x: 6000, y: 0 };
  d.nodes.b = { x: 6000, y: 6000 };
  d.walls.middle = { ...d.walls.w0, a: "a", b: "b" };
  d.rooms.left = {
    anchor: { x: 3000, y: 3000 },
    name: "左",
    type: "bedroom",
    floorMaterialId: "floor-wood-1",
    floorElevation: 0,
    ceilingHeight: 2800,
  };
  d.rooms.right = { ...d.rooms.left, anchor: { x: 9000, y: 3000 }, name: "右" };
  const document = normalize(d, []);
  const left = regions(document).find((room) => room.id === "left")!;
  const right = regions(document).find((room) => room.id === "right")!;
  return { document, left, right };
}

function piece(x: number, y: number): Furniture {
  return {
    categoryId: "bed",
    presetId: "bed-1",
    x,
    y,
    rotation: 0,
    width: 1500,
    depth: 2000,
    height: 900,
    locked: false,
    origin: "auto",
  };
}

function inRoom(furniture: Record<string, Furniture>, polygon: ReturnType<typeof regions>[number]["polygon"]) {
  return Object.values(furniture).filter((item) => contains(polygon, item));
}

describe("composePlanLayout", () => {
  it("keeps a seeded room and fills an empty room", () => {
    const { document, left, right } = twoBedrooms();
    const leftPiece = piece(left.room.anchor.x, left.room.anchor.y);
    const before = JSON.stringify(document);
    const seeded = composePlanLayout(withoutFurniture(document), {
      schemaVersion: 1,
      catalogVersion: "1",
      generatorVersion: "1",
      furniture: { "seed-left": leftPiece, outside: piece(-10000, -10000) },
    });

    expect(JSON.stringify(document)).toBe(before);
    expect(seeded.seedDisposition).toBe("applied");
    expect(inRoom(seeded.document.furniture, left.polygon)).toEqual([leftPiece]);
    expect(inRoom(seeded.document.furniture, right.polygon).length).toBeGreaterThan(0);
    expect(inRoom(seeded.document.furniture, right.polygon).some((item) => item.x === leftPiece.x && item.y === leftPiece.y)).toBe(false);
    expect(seeded.document.furniture.outside).toBeUndefined();
    expect(composePlanLayout(withoutFurniture(document), null).document).toEqual(defaultLayout(document).document);
    expect(composePlanLayout(withoutFurniture(document), null).seedDisposition).toBe("absent");
  });

  it("ignores a seed from another catalog version", () => {
    const { document, left } = twoBedrooms();
    const leftPiece = piece(left.room.anchor.x, left.room.anchor.y);
    const seeded = composePlanLayout(withoutFurniture(document), {
      schemaVersion: 1,
      catalogVersion: "999",
      generatorVersion: "1",
      furniture: { "seed-left": leftPiece },
    });

    expect(seeded.seedDisposition).toBe("stale");
    expect(seeded.document.furniture["seed-left"]).toBeUndefined();
    expect(Object.keys(seeded.document.furniture).length).toBeGreaterThan(0);
  });

  it("rejects a plan that already has furniture", () => {
    const { document } = twoBedrooms();
    const furnished = withoutFurniture(document);
    furnished.furniture.extra = piece(3000, 3000);

    expect(() => composePlanLayout(furnished, null)).toThrow(/no furniture/);
  });
});
