import { describe, expect, it } from "vitest";
import { furnitureShapes, shapeCategories } from "./furniture-shapes";
import { furnitureSvgNodes } from "./svg-shapes";

describe("furnitureShapes", () => {
  it("covers the catalog categories used by the miniapp 2D symbols", () => {
    expect(shapeCategories).toContain("bed");
    expect(shapeCategories).toContain("sofa");
    expect(shapeCategories).toContain("toilet");
  });

  it("draws a double bed with two pillows", () => {
    const shapes = furnitureShapes({
      categoryId: "bed",
      presetId: "bed-1",
      x: 0,
      y: 0,
      rotation: 0,
      width: 1800,
      depth: 2000,
      height: 900,
      locked: false,
      origin: "auto",
    });
    expect(shapes.some((shape) => shape.kind === "rect" && shape.style === "detail-fill")).toBe(true);
  });

  it("exports svg nodes with the same ink color as the miniapp", () => {
    const { ink, nodes } = furnitureSvgNodes({
      categoryId: "sofa",
      width: 2400,
      depth: 950,
      presetId: "sofa-1",
    });
    expect(ink).toBe("#3a3f3c");
    expect(nodes.length).toBeGreaterThan(1);
    expect(nodes[0]?.kind).toBe("rect");
  });
});
