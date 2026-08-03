import { describe, expect, it } from "vitest";

import { toThreeSceneData } from "../miniprogram/lib/floorplan/three-scene";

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

describe("3D floorplan door openings", () => {
  it("projects a provider span along the vertical host wall", () => {
    const scene = toThreeSceneData({
      id: "snapshot-3d-door",
      floor_plan_snapshot_id: "floorplan-3d-door",
      rooms: [
        { roomId: "left", name: "客厅", roomContour: rectangle(0, 0, 3000, 6000) },
        { roomId: "right", name: "卧室", roomContour: rectangle(3000, 0, 6000, 6000) },
      ],
      walls: [
        {
          id: "vertical-wall",
          location: { p0: { x: 3000, y: 0 }, p1: { x: 3000, y: 6000 } },
          thickness: 120,
        },
      ],
      openings: [
        {
          id: "misaligned-door",
          doorType: 1,
          // 原始洞口线横跨墙体,中点位于墙轴上,门宽应沿墙的 Y 轴。
          plan_span: [{ x: 2400, y: 3000 }, { x: 3600, y: 3000 }],
          segmentInfos: [{ hosts: ["vertical-wall"], openSide: "left" }],
        },
      ],
      element_mesh_summary: [],
    });

    expect(scene).not.toBeNull();
    expect(scene?.walls).toHaveLength(1);
    expect(scene?.walls[0].openings).toHaveLength(1);
    expect(scene?.walls[0].openings[0].t1 - scene?.walls[0].openings[0].t0).toBeCloseTo(1200);
  });
});
