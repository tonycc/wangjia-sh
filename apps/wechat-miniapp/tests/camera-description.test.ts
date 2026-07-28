import { describe, expect, it } from "vitest";

import {
  describeCameraPreset,
  filterRoomDoorMidpoints,
} from "../miniprogram/lib/floorplan/camera-presets";
import type { Point2D } from "../miniprogram/lib/floorplan/geometry";

// 客厅 4000×3000mm,入户门在底边(南向)右侧
const LIVING: Point2D[] = [
  { x: 0, y: 0 },
  { x: 4000, y: 0 },
  { x: 4000, y: 3000 },
  { x: 0, y: 3000 },
];

const SOFA = { areaMm2: 2200 * 900, xMm: 1400, yMm: 2600, name: "沙发" };
const COFFEE = { areaMm2: 1200 * 600, xMm: 1400, yMm: 1600, name: "茶几" };
const TV = { areaMm2: 2000 * 400, xMm: 1400, yMm: 300, name: "电视柜" };

describe("describeCameraPreset", () => {
  it("describes a preset looking at the hero furniture", () => {
    const result = describeCameraPreset({
      camera: { eyeXMm: 3400, eyeYMm: 600, targetXMm: 1400, targetYMm: 2400 },
      presetIndex: 0,
      furniture: [SOFA, COFFEE, TV],
      roomPolygon: LIVING,
    });
    expect(result.title).toBe("机位 1 · 主要朝向沙发区");
    expect(result.desc).toContain("预计包含");
    expect(result.desc).toContain("沙发");
  });

  it("uses 入户侧 prefix when the eye is near the room door", () => {
    const result = describeCameraPreset({
      camera: { eyeXMm: 3400, eyeYMm: 300, targetXMm: 1400, targetYMm: 2400 },
      presetIndex: 1,
      furniture: [SOFA, COFFEE, TV],
      roomPolygon: LIVING,
      doorMidpoints: [{ x: 3300, y: 0 }], // 入户门中点贴底边,距 eye 约 400mm
    });
    expect(result.title).toBe("机位 2 · 从入户侧看向沙发区");
  });

  it("omits 入户侧 when the door is far from the eye", () => {
    const result = describeCameraPreset({
      camera: { eyeXMm: 3400, eyeYMm: 300, targetXMm: 1400, targetYMm: 2400 },
      presetIndex: 0,
      furniture: [SOFA, COFFEE, TV],
      roomPolygon: LIVING,
      doorMidpoints: [{ x: 200, y: 3000 }], // 门在对角,距 eye 约 4400mm > 对角线 1/4
    });
    expect(result.title).toBe("机位 1 · 主要朝向沙发区");
  });

  it("labels custom (fine-tuned) cameras as 自定义视角", () => {
    const result = describeCameraPreset({
      camera: { eyeXMm: 3400, eyeYMm: 600, targetXMm: 1400, targetYMm: 2400 },
      presetIndex: -1,
      furniture: [SOFA, COFFEE, TV],
      roomPolygon: LIVING,
    });
    expect(result.title).toBe("自定义视角 · 主要朝向沙发区");
  });

  it("falls back when the room has no named furniture", () => {
    const result = describeCameraPreset({
      camera: { eyeXMm: 3400, eyeYMm: 600, targetXMm: 1400, targetYMm: 2400 },
      presetIndex: 2,
      furniture: [],
      roomPolygon: LIVING,
    });
    expect(result.title).toBe("机位 3 · 推荐视角");
    expect(result.desc).toBe("预计呈现该空间整体布局");
  });

  it("excludes furniture outside the fan from 预计包含", () => {
    // 视线朝北(看向沙发),电视柜在南侧 eye 背后 → 不应包含
    const result = describeCameraPreset({
      camera: { eyeXMm: 1400, eyeYMm: 600, targetXMm: 1400, targetYMm: 2600 },
      presetIndex: 0,
      furniture: [SOFA, TV],
      roomPolygon: LIVING,
    });
    expect(result.desc).toContain("沙发");
    expect(result.desc).not.toContain("电视柜");
  });
});

describe("filterRoomDoorMidpoints", () => {
  it("keeps openings whose midpoint hugs the room boundary", () => {
    const inside = [
      { x: 3200, y: -120 },
      { x: 3200, y: 120 },
    ]; // 中点 (3200,0) 在底边上
    const outside = [
      { x: 6000, y: 0 },
      { x: 6000, y: 800 },
    ]; // 远离房间
    const result = filterRoomDoorMidpoints([inside, outside], LIVING);
    expect(result).toEqual([{ x: 3200, y: 0 }]);
  });
});
