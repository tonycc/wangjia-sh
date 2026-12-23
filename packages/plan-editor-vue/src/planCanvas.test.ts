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
});
