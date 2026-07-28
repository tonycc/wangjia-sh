import { describe, expect, it } from "vitest";

import {
  roomCameraPresets,
  sightlineStaysInsidePolygon,
} from "../miniprogram/lib/floorplan/camera-presets";
import type { Point2D } from "../miniprogram/lib/floorplan/geometry";

describe("room camera presets", () => {
  it("keeps exactly two distinct recommended views in a regular room", () => {
    const room: Point2D[] = [
      { x: 0, y: 0 },
      { x: 5000, y: 0 },
      { x: 5000, y: 4200 },
      { x: 0, y: 4200 },
    ];
    const sofa = {
      areaMm2: 2200 * 900,
      depthMm: 900,
      frontDeg: -90,
      name: "三人沙发",
      widthMm: 2200,
      xMm: 2500,
      yMm: 3200,
    };

    const presets = roomCameraPresets(room, [sofa], "客厅");

    expect(presets).toHaveLength(2);
    for (const preset of presets) {
      expect(
        sightlineStaysInsidePolygon(
          { x: preset.eyeXMm, y: preset.eyeYMm },
          { x: preset.targetXMm, y: preset.targetYMm },
          room,
        ),
      ).toBe(true);
      expect(
        Math.abs(preset.eyeXMm - sofa.xMm) <= sofa.widthMm / 2 + 180
        && Math.abs(preset.eyeYMm - sofa.yMm) <= sofa.depthMm / 2 + 180,
      ).toBe(false);
    }
  });

  it("rejects sightlines that cross the missing corner of a concave room", () => {
    const room: Point2D[] = [
      { x: 0, y: 0 },
      { x: 5000, y: 0 },
      { x: 5000, y: 2000 },
      { x: 2000, y: 2000 },
      { x: 2000, y: 5000 },
      { x: 0, y: 5000 },
    ];

    expect(
      sightlineStaysInsidePolygon(
        { x: 4200, y: 1000 },
        { x: 1000, y: 4200 },
        room,
      ),
    ).toBe(false);

    const presets = roomCameraPresets(
      room,
      [{
        areaMm2: 2000 * 900,
        depthMm: 900,
        frontDeg: -90,
        name: "三人沙发",
        widthMm: 2000,
        xMm: 1000,
        yMm: 4000,
      }],
      "客厅",
    );

    expect(presets.length).toBeGreaterThan(0);
    for (const preset of presets) {
      expect(
        sightlineStaysInsidePolygon(
          { x: preset.eyeXMm, y: preset.eyeYMm },
          { x: preset.targetXMm, y: preset.targetYMm },
          room,
        ),
      ).toBe(true);
    }
  });
});
