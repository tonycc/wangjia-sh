import { describe, expect, it } from "vitest";

import { toConfirmStructure } from "../miniprogram/lib/floorplan/plan-view";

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

describe("2D floorplan door symbols", () => {
  it("does not infer a double door from a wide provider span", () => {
    const structure = toConfirmStructure({
      id: "snapshot-1",
      floor_plan_snapshot_id: "floorplan-1",
      rooms: [
        { roomId: "lower", name: "客厅", roomContour: rectangle(0, 0, 6000, 3000) },
        { roomId: "upper", name: "走廊", roomContour: rectangle(0, 3000, 6000, 6000) },
      ],
      walls: [
        {
          id: "shared-wall",
          location: { p0: { x: 0, y: 3000 }, p1: { x: 6000, y: 3000 } },
          thickness: 240,
        },
      ],
      openings: [
        {
          id: "wide-door",
          doorType: 1,
          plan_span: [{ x: 2000, y: 3000 }, { x: 4000, y: 3000 }],
          segmentInfos: [{ hosts: ["shared-wall"], openSide: "left" }],
        },
      ],
      element_mesh_summary: [],
    });

    expect(structure.openingSegments).toHaveLength(1);
    expect(structure.openingSegments[0].kind).toBe("door");
  });

  it("aligns a provider door span with its vertical host wall", () => {
    const structure = toConfirmStructure({
      id: "snapshot-vertical-door",
      floor_plan_snapshot_id: "floorplan-vertical-door",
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
          // Provider 返回了垂直墙的横向穿墙线,中点仍在墙中心线上。
          plan_span: [{ x: 2400, y: 3000 }, { x: 3600, y: 3000 }],
          segmentInfos: [{ hosts: ["vertical-wall"], openSide: "left" }],
        },
      ],
      element_mesh_summary: [],
    });

    expect(structure.openingSegments).toHaveLength(1);
    expect(structure.openingSegments[0].styleText).toContain("rotate(-90.000deg)");
  });

  it("aligns a provider door span with its horizontal host wall", () => {
    const structure = toConfirmStructure({
      id: "snapshot-horizontal-door",
      floor_plan_snapshot_id: "floorplan-horizontal-door",
      rooms: [
        { roomId: "lower", name: "客厅", roomContour: rectangle(0, 0, 6000, 3000) },
        { roomId: "upper", name: "卧室", roomContour: rectangle(0, 3000, 6000, 6000) },
      ],
      walls: [
        {
          id: "horizontal-wall",
          location: { p0: { x: 0, y: 3000 }, p1: { x: 6000, y: 3000 } },
          thickness: 120,
        },
      ],
      openings: [
        {
          id: "misaligned-door",
          doorType: 1,
          plan_span: [{ x: 3000, y: 2400 }, { x: 3000, y: 3600 }],
          segmentInfos: [{ hosts: ["horizontal-wall"], openSide: "left" }],
        },
      ],
      element_mesh_summary: [],
    });

    expect(structure.openingSegments).toHaveLength(1);
    expect(structure.openingSegments[0].styleText).toContain("rotate(0.000deg)");
  });

  it("opens toward the adjacent wall when the provider omits openSide", () => {
    const buildStructure = (openSide?: string) => toConfirmStructure({
      id: `snapshot-door-wall-fallback-${openSide ?? "missing"}`,
      floor_plan_snapshot_id: `floorplan-door-wall-fallback-${openSide ?? "missing"}`,
      rooms: [
        { roomId: "lower", name: "客厅", roomContour: rectangle(0, 0, 6000, 3000) },
        { roomId: "upper", name: "卧室", roomContour: rectangle(0, 3000, 6000, 6000) },
      ],
      walls: [
        {
          id: "shared-wall",
          location: { p0: { x: 0, y: 3000 }, p1: { x: 6000, y: 3000 } },
          thickness: 120,
        },
        {
          // 门洞右端向下延伸的墙体，表示合页应优先落在靠墙端。
          id: "adjacent-wall",
          location: { p0: { x: 3600, y: 3000 }, p1: { x: 3600, y: 4200 } },
          thickness: 120,
        },
      ],
      openings: [
        {
          id: "door-without-direction",
          doorType: 1,
          plan_span: [{ x: 2400, y: 3000 }, { x: 3600, y: 3000 }],
          segmentInfos: [{ hosts: ["shared-wall"], ...(openSide ? { openSide } : {}) }],
        },
      ],
      element_mesh_summary: [],
    });

    const missingDirection = buildStructure().openingSegments[0];
    const providerRight = buildStructure("right").openingSegments[0];
    const providerLeft = buildStructure("left").openingSegments[0];
    expect(missingDirection).toBeDefined();
    expect(providerRight).toBeDefined();
    expect(providerLeft).toBeDefined();
    expect(missingDirection.styleText).toBe(providerRight.styleText);
    expect(missingDirection.styleText).toBe(providerLeft.styleText);
  });

  it("prefers the interior side for balcony and bathroom doors", () => {
    const buildStructure = (upperName: string, lowerName: string) => toConfirmStructure({
      id: `snapshot-${upperName}-${lowerName}`,
      floor_plan_snapshot_id: `floorplan-${upperName}-${lowerName}`,
      rooms: [
        { roomId: "lower", name: lowerName, roomContour: rectangle(0, 0, 4000, 3000) },
        { roomId: "upper", name: upperName, roomContour: rectangle(0, 3000, 4000, 6000) },
      ],
      walls: [
        {
          id: "shared-wall",
          location: { p0: { x: 0, y: 3000 }, p1: { x: 4000, y: 3000 } },
          thickness: 120,
        },
      ],
      openings: [
        {
          id: "special-room-door",
          doorType: 1,
          plan_span: [{ x: 1600, y: 3000 }, { x: 2600, y: 3000 }],
          segmentInfos: [{ hosts: ["shared-wall"] }],
        },
      ],
      element_mesh_summary: [],
    });

    const balconyInside = buildStructure("阳台", "客厅").openingSegments[0].styleText;
    const balconyOutside = buildStructure("客厅", "阳台").openingSegments[0].styleText;
    const bathroomInside = buildStructure("卫生间", "客厅").openingSegments[0].styleText;
    const bathroomOutside = buildStructure("客厅", "卫生间").openingSegments[0].styleText;

    expect(balconyInside).not.toBe(balconyOutside);
    expect(bathroomInside).not.toBe(bathroomOutside);
  });

  it("uses roomType when a structure room has no display name", () => {
    const structure = toConfirmStructure({
      id: "snapshot-room-type-door",
      floor_plan_snapshot_id: "floorplan-room-type-door",
      rooms: [
        { roomId: "living", roomType: "客厅", roomContour: rectangle(0, 0, 4000, 3000) },
        { roomId: "bathroom", roomType: "卫生间", roomContour: rectangle(0, 3000, 4000, 6000) },
      ],
      walls: [
        {
          id: "shared-wall",
          location: { p0: { x: 0, y: 3000 }, p1: { x: 4000, y: 3000 } },
          thickness: 120,
        },
      ],
      openings: [
        {
          id: "bathroom-door",
          doorType: 1,
          plan_span: [{ x: 1600, y: 3000 }, { x: 2600, y: 3000 }],
          segmentInfos: [{ hosts: ["shared-wall"] }],
        },
      ],
      element_mesh_summary: [],
    });

    expect(structure.openingSegments[0].styleText).toContain("scaleY(-1)");
  });

});
