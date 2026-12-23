import { describe, expect, it } from "vitest";
import {
  computeDragRotation,
  normalizeAngle,
  rotateHandleGeometry,
} from "./furnitureRotation";

describe("furnitureRotation", () => {
  it("normalizes arbitrary angles into [0, 360) integers", () => {
    expect(normalizeAngle(0)).toBe(0);
    expect(normalizeAngle(-0)).toBe(0);
    expect(normalizeAngle(360)).toBe(0);
    expect(normalizeAngle(-45)).toBe(315);
    expect(normalizeAngle(405.4)).toBe(45);
    expect(normalizeAngle(Number.NaN)).toBe(0);
  });

  it("computes arbitrary drag rotation angles relative to start pointer angle", () => {
    const center = { x: 1000, y: 1000 };
    const startPoint = { x: 1000, y: 1500 }; // 90 deg

    // Drag to 135 deg (+45 deg from start) -> 0 + 45 = 45
    const rotated45 = computeDragRotation({
      startRotation: 0,
      center,
      startPoint,
      currentPoint: { x: 500, y: 1500 },
    });
    expect(rotated45).toBe(45);

    // Drag to -135 deg (+135 deg from start) -> 0 + 135 = 135
    const rotated135 = computeDragRotation({
      startRotation: 0,
      center,
      startPoint,
      currentPoint: { x: 500, y: 500 },
    });
    expect(rotated135).toBe(135);

    // Starting at 30 deg, rotating -45 deg -> 345 deg
    const rotatedWrap = computeDragRotation({
      startRotation: 30,
      center,
      startPoint,
      currentPoint: { x: 1500, y: 1500 },
    });
    expect(rotatedWrap).toBe(345);
  });

  it("snaps within 3 degrees of cardinal angles unless altKey is held", () => {
    const center = { x: 0, y: 0 };
    const startPoint = { x: 0, y: 1000 }; // 90 deg
    const pointAt = (degFromStart: number) => {
      const rad = ((90 + degFromStart) * Math.PI) / 180;
      return { x: Math.cos(rad) * 1000, y: Math.sin(rad) * 1000 };
    };

    // 2 degrees -> snaps to 0
    expect(
      computeDragRotation({ startRotation: 0, center, startPoint, currentPoint: pointAt(2) }),
    ).toBe(0);
    // 358 degrees (-2) -> snaps to 0 across wraparound
    expect(
      computeDragRotation({ startRotation: 0, center, startPoint, currentPoint: pointAt(-2) }),
    ).toBe(0);
    // 88 degrees -> snaps to 90
    expect(
      computeDragRotation({ startRotation: 0, center, startPoint, currentPoint: pointAt(88) }),
    ).toBe(90);
    // With altKey, preserves fine 2 deg / 88 deg
    expect(
      computeDragRotation({
        startRotation: 0,
        center,
        startPoint,
        currentPoint: pointAt(2),
        altKey: true,
      }),
    ).toBe(2);
    expect(
      computeDragRotation({
        startRotation: 0,
        center,
        startPoint,
        currentPoint: pointAt(88),
        altKey: true,
      }),
    ).toBe(88);
  });

  it("snaps to 15-degree increments when shiftKey is held", () => {
    const center = { x: 0, y: 0 };
    const startPoint = { x: 0, y: 1000 };
    const pointAt = (degFromStart: number) => {
      const rad = ((90 + degFromStart) * Math.PI) / 180;
      return { x: Math.cos(rad) * 1000, y: Math.sin(rad) * 1000 };
    };

    expect(
      computeDragRotation({
        startRotation: 0,
        center,
        startPoint,
        currentPoint: pointAt(22),
        shiftKey: true,
      }),
    ).toBe(15);
    expect(
      computeDragRotation({
        startRotation: 0,
        center,
        startPoint,
        currentPoint: pointAt(38),
        shiftKey: true,
      }),
    ).toBe(45);
  });

  it("positions rotate handle above furniture top edge with bounded stem and radius", () => {
    const geom = rotateHandleGeometry({ width: 1400, depth: 600 });
    expect(geom.stemStartY).toBe(300);
    expect(geom.cy).toBeGreaterThan(geom.stemStartY);
    expect(geom.cy - geom.r).toBeGreaterThan(geom.stemStartY);
    expect(geom.r).toBeGreaterThanOrEqual(105);
    expect(geom.r).toBeLessThanOrEqual(140);
  });
});
