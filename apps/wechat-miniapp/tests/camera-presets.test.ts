import { describe, expect, it } from "vitest";

import {
  isCameraPresetSafe,
  roomCameraPresets,
  sightlineStaysInsidePolygon,
} from "../miniprogram/lib/floorplan/camera-presets";
import type { Point2D } from "../miniprogram/lib/floorplan/geometry";

describe("room camera presets", () => {
  it("keeps only the highest-scoring view in a regular room", () => {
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

    expect(presets).toHaveLength(1);
    for (const preset of presets) {
      // 沙发正面朝南(-Y)，最高分机位应站在其正面半球，不能拍沙发背板。
      expect(preset.eyeYMm).toBeLessThan(sofa.yMm);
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

  it("keeps a bedroom camera outside the physical wardrobe footprint", () => {
    const room: Point2D[] = [
      { x: 0, y: 0 },
      { x: 4000, y: 0 },
      { x: 4000, y: 4000 },
      { x: 0, y: 4000 },
    ];
    const bed = {
      areaMm2: 1800 * 2000,
      depthMm: 2000,
      frontDeg: 180,
      heightMm: 500,
      name: "双人床",
      widthMm: 1800,
      xMm: 3000,
      yMm: 2000,
    };
    const wardrobe = {
      areaMm2: 2400 * 600,
      depthMm: 600,
      frontDeg: 0,
      heightMm: 2200,
      name: "衣柜",
      widthMm: 2400,
      xMm: 500,
      yMm: 2000,
    };

    const [preset] = roomCameraPresets(room, [bed, wardrobe], "次卧");

    expect(preset).toBeDefined();
    // frontDeg=0 时进深沿 X、面宽沿 Y；旧实现把二者写反，会把机位放进衣柜。
    const outsideDepth =
      Math.abs(preset.eyeXMm - wardrobe.xMm) - wardrobe.depthMm / 2;
    const outsideWidth =
      Math.abs(preset.eyeYMm - wardrobe.yMm) - wardrobe.widthMm / 2;
    const wardrobeClearance = Math.hypot(
      Math.max(outsideDepth, 0),
      Math.max(outsideWidth, 0),
    );
    expect(wardrobeClearance).toBeGreaterThanOrEqual(500);
  });

  it("does not aim through a high wardrobe on the way to the room hero", () => {
    const room: Point2D[] = [
      { x: 0, y: 0 },
      { x: 6000, y: 0 },
      { x: 6000, y: 4000 },
      { x: 0, y: 4000 },
    ];
    const furniture = [
      {
        areaMm2: 1800 * 2000,
        depthMm: 2000,
        frontDeg: 180,
        heightMm: 500,
        name: "双人床",
        widthMm: 1800,
        xMm: 5000,
        yMm: 2000,
      },
      {
        areaMm2: 2400 * 600,
        depthMm: 600,
        frontDeg: 0,
        heightMm: 2200,
        name: "衣柜",
        widthMm: 2400,
        xMm: 3500,
        yMm: 2000,
      },
    ];
    const directCamera = {
      eyeXMm: 1875,
      eyeYMm: 2000,
      targetXMm: 5000,
      targetYMm: 2000,
    };

    expect(isCameraPresetSafe(directCamera, room, furniture)).toBe(false);
    const [preset] = roomCameraPresets(room, furniture, "次卧");
    expect(preset).toBeDefined();
    expect(isCameraPresetSafe(preset, room, furniture, [], 1200)).toBe(true);
  });

  it("rejects a view crossing a structural column", () => {
    const room: Point2D[] = [
      { x: 0, y: 0 },
      { x: 5000, y: 0 },
      { x: 5000, y: 3000 },
      { x: 0, y: 3000 },
    ];
    const column = {
      bottomMm: 0,
      topMm: 2800,
      points: [
        { x: 2400, y: 1200 },
        { x: 2600, y: 1200 },
        { x: 2600, y: 1800 },
        { x: 2400, y: 1800 },
      ],
    };
    const camera = {
      eyeXMm: 500,
      eyeYMm: 1500,
      targetXMm: 4500,
      targetYMm: 1500,
    };

    expect(isCameraPresetSafe(camera, room, [], [column])).toBe(false);
  });

  it("samples long sightlines densely enough to catch a narrow concave notch", () => {
    const room: Point2D[] = [
      { x: 0, y: 0 },
      { x: 2380, y: 0 },
      { x: 2380, y: 1100 },
      { x: 2460, y: 1100 },
      { x: 2460, y: 0 },
      { x: 5000, y: 0 },
      { x: 5000, y: 2000 },
      { x: 0, y: 2000 },
    ];

    expect(
      sightlineStaysInsidePolygon(
        { x: 500, y: 1000 },
        { x: 4500, y: 1000 },
        room,
      ),
    ).toBe(false);
  });
});
