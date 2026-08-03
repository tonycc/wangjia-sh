import { describe, expect, it } from "vitest";

import { toConfirmStructure } from "../miniprogram/lib/floorplan/plan-view";
import { toThreeSceneData } from "../miniprogram/lib/floorplan/three-scene";
import { resolveWallThicknessMm } from "../miniprogram/lib/floorplan/wall-thickness";

function rectangle(x0: number, y0: number, x1: number, y1: number) {
  return {
    curves: [
      { p0: { x: x0, y: y0 }, p1: { x: x1, y: y0 } },
      { p0: { x: x1, y: y0 }, p1: { x: x1, y: y1 } },
      { p0: { x: x1, y: y1 }, p1: { x: x0, y: y1 } },
      { p0: { x: x0, y: y1 }, p1: { x: x0, y: y0 } },
    ],
  };
}

describe("floorplan wall thickness", () => {
  it.each([undefined, null, 0, -120, "invalid"])(
    "falls back to 240mm for invalid value %s",
    (value) => {
      expect(resolveWallThicknessMm(value)).toBe(240);
    },
  );

  it("keeps a valid provider thickness", () => {
    expect(resolveWallThicknessMm("120")).toBe(120);
  });

  it("uses semantic 2D thickness while retaining distinct bearing-wall styling", () => {
    const structure = toConfirmStructure({
      id: "snapshot-wall-semantics",
      floor_plan_snapshot_id: "floorplan-wall-semantics",
      rooms: [
        { roomId: "lower", name: "客厅", roomContour: rectangle(0, 0, 6000, 3000) },
        { roomId: "upper", name: "卧室", roomContour: rectangle(0, 3000, 6000, 6000) },
      ],
      walls: [
        {
          id: "exterior-wall",
          bearing: false,
          location: { p0: { x: 0, y: 0 }, p1: { x: 6000, y: 0 } },
          thickness: 240,
        },
        {
          id: "interior-wall",
          bearing: false,
          location: { p0: { x: 0, y: 3000 }, p1: { x: 6000, y: 3000 } },
          thickness: 240,
        },
        {
          id: "bearing-wall",
          bearing: true,
          location: { p0: { x: 6000, y: 0 }, p1: { x: 6000, y: 6000 } },
          thickness: 240,
        },
      ],
      openings: [
        {
          id: "interior-door",
          doorType: 1,
          plan_span: [{ x: 2400, y: 3000 }, { x: 3600, y: 3000 }],
          segmentInfos: [{ hosts: ["interior-wall"], openSide: "left" }],
        },
      ],
      element_mesh_summary: [],
    });

    const byId = new Map(structure.wallSegments.map((wall) => [wall.id, wall]));
    expect(byId.get("exterior-wall-0")?.kindClass).toContain("wall-line-exterior");
    expect(byId.get("interior-wall-0")?.kindClass).toContain("wall-line-interior");
    expect(byId.get("bearing-wall-0")?.kindClass).toContain("wall-line-bearing");
    const exteriorHeight = byId.get("exterior-wall-0")?.styleText.match(/height: ([^;]+)/)?.[1];
    const interiorHeight = byId.get("interior-wall-0")?.styleText.match(/height: ([^;]+)/)?.[1];
    expect(exteriorHeight).toBe("24.70rpx");
    expect(interiorHeight).toBe("12.35rpx");
    expect(byId.get("bearing-wall-0")?.styleText).toContain("height: 24.70rpx");
    expect(structure.openingSegments[0].gapStyleText).toContain("height: 12.35rpx");
  });

  it("keeps the provider thickness in the 3D structure", () => {
    const scene = toThreeSceneData({
      id: "snapshot-wall-3d-source",
      floor_plan_snapshot_id: "floorplan-wall-3d-source",
      rooms: [
        { roomId: "room", name: "客厅", roomContour: rectangle(0, 0, 6000, 3000) },
      ],
      walls: [
        {
          id: "provider-wall",
          location: { p0: { x: 0, y: 0 }, p1: { x: 6000, y: 0 } },
          thickness: 180,
        },
      ],
      openings: [],
      element_mesh_summary: [],
    });

    expect(scene?.walls[0].thickness).toBe(180);
  });
});
