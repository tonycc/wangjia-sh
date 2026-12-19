import { describe, expect, it } from "vitest";
import { isWallMounted } from "../internal/floor-items";
import { catalog } from "../internal/layout-candidates";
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

  it("draws every wall-mounted category inside its footprint", () => {
    for (const [categoryId, { sizes: [[width, depth]] }] of Object.entries(catalog.categories)) {
      if (!isWallMounted({ categoryId })) continue;
      expect(shapeCategories).toContain(categoryId);
      for (const node of furnitureSvgNodes({ categoryId, width, depth, presetId: `${categoryId}-1` }).nodes) {
        const points = node.kind === "rect" ? [[node.x, node.y], [node.x + node.width, node.y + node.height]]
          : node.kind === "line" ? [[node.x1, node.y1], [node.x2, node.y2]]
          : node.kind === "polyline" ? node.points.split(" ").map((p) => p.split(",").map(Number)) : [];
        expect(points.length).toBeGreaterThan(0);
        for (const [x, y] of points) {
          expect(x).toBeGreaterThanOrEqual(-1e-6);
          expect(x).toBeLessThanOrEqual(width + 1e-6);
          expect(y).toBeGreaterThanOrEqual(-1e-6);
          expect(y).toBeLessThanOrEqual(depth + 1e-6);
        }
      }
    }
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
