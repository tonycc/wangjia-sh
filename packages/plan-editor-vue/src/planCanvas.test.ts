import { describe, expect, it } from "vitest";
import { planCanvas } from "./planCanvas";

type PlanDocument = Parameters<typeof planCanvas>[0];

describe("planCanvas", () => {
  it("draws rugs below and wall items above other furniture", () => {
    const item = (categoryId: string) => ({
      categoryId, presetId: `${categoryId}-1`, x: 0, y: 0, rotation: 0, width: 1000, depth: 600, height: 400,
    });
    const document = {
      nodes: { n1: { x: 0, y: 0 }, n2: { x: 4000, y: 0 } },
      walls: {}, openings: {}, structuralElements: {}, rooms: {}, measurements: {},
      furniture: { art: item("wall-art"), table: item("coffee-table"), rug: item("rug"), sofa: item("sofa") },
    } as unknown as PlanDocument;
    expect(planCanvas(document).furniture.map(({ id }) => id)).toEqual(["rug", "table", "sofa", "art"]);
  });

  it("distinguishes low sill/curb walls from full-height load-bearing walls", () => {
    const document = {
      nodes: {
        n1: { x: 0, y: 0 },
        n2: { x: 3000, y: 0 },
        n3: { x: 3000, y: 3000 },
        n4: { x: 0, y: 3000 },
      },
      walls: {
        fullBearing: { a: "n1", b: "n2", thickness: 240, bottom: 0, top: 2800, structure: "load_bearing" },
        fullPartition: { a: "n2", b: "n3", thickness: 120, bottom: 0, top: 2800, structure: "partition" },
        baySill: { a: "n3", b: "n4", thickness: 120, bottom: 0, top: 330, structure: "load_bearing" },
      },
      openings: {},
      structuralElements: {},
      rooms: {},
      measurements: {},
      furniture: {},
    } as unknown as PlanDocument;

    const walls = new Map(planCanvas(document).walls.map((wall) => [wall.id, wall]));
    expect(walls.get("fullBearing")).toMatchObject({ fill: "#2f3330", lowWall: false, heightMm: 2800 });
    expect(walls.get("fullPartition")).toMatchObject({ fill: "#9ea39c", lowWall: false, heightMm: 2800 });
    expect(walls.get("baySill")).toMatchObject({ fill: "#d9d6ce", lowWall: true, heightMm: 330 });
  });
});
