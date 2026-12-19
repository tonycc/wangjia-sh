import { describe, expect, it } from "vitest";
import { area, contains, emptyDocument, structuralSurfaces, type Document, type Point } from "./index";

/** 水平墙 host 上有一扇窗（0.8～1.8m、高 0.9～2.2m），墙 joint 从 host 左端斜向接入。 */
function plan(end: Point): Document {
  const document = emptyDocument("p", "s", "测试");
  document.nodes = { a: { x: 0, y: 0 }, b: { x: 4000, y: 0 }, c: end };
  const wall = { thickness: 200, bottom: 0, top: 2800, structure: "partition" as const };
  document.walls = { host: { ...wall, a: "a", b: "b" }, joint: { ...wall, a: "c", b: "a" } };
  document.openings = {
    window: { wallId: "host", offset: 530, width: 1000, sill: 900, head: 2200, kind: "window", hinge: null, swingSide: null },
  };
  return document;
}
const solid = (document: Document, x: number, y: number, z: number) =>
  structuralSurfaces(document).some(s => /^(host|joint)-\d+$/.test(s.id) && z > s.bottom && z < s.top && contains(s.polygon, { x, y }));

describe("structuralSurfaces", () => {
  it("斜接墙的延长部分为门窗让位，门窗上下仍填满", () => {
    const document = plan({ x: -3000, y: 500 });
    expect(solid(document, 60, 0, 1500)).toBe(false);
    expect(solid(document, 60, 0, 500)).toBe(true);
    expect(solid(document, 60, 0, 2500)).toBe(true);
    // 墙体本身不裁
    expect(solid(document, -1000, 1000 / 6, 1500)).toBe(true);
  });

  it("门窗远离墙端时，转角保持填满且不增加分层", () => {
    const document = plan({ x: 0, y: 3000 });
    document.openings.window.offset = 2000;
    expect(solid(document, -90, -90, 1500)).toBe(true);
    const joint = structuralSurfaces(document).filter(s => s.id.startsWith("joint-"));
    expect(joint).toHaveLength(1);
    expect(area(joint[0].polygon)).toBeCloseTo(200 * 3200);
  });
});
