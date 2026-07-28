import { describe, expect, it } from "vitest";

import { rayPolygonIntersection } from "../miniprogram/lib/floorplan/geometry";
import type { Point2D } from "../miniprogram/lib/floorplan/geometry";

// 4000×3000mm 矩形,原点左下
const RECT: Point2D[] = [
  { x: 0, y: 0 },
  { x: 4000, y: 0 },
  { x: 4000, y: 3000 },
  { x: 0, y: 3000 },
];

// L 形(凹形)房间:4000×3000,右上角 2000×1500 缺角
const L_SHAPE: Point2D[] = [
  { x: 0, y: 0 },
  { x: 4000, y: 0 },
  { x: 4000, y: 1500 },
  { x: 2000, y: 1500 },
  { x: 2000, y: 3000 },
  { x: 0, y: 3000 },
];

describe("rayPolygonIntersection", () => {
  it("returns distance to the nearest edge along the ray", () => {
    const origin = { x: 2000, y: 1500 }; // 矩形中心
    expect(rayPolygonIntersection(origin, 0, RECT)).toBeCloseTo(2000, 6); // 向东
    expect(rayPolygonIntersection(origin, Math.PI / 2, RECT)).toBeCloseTo(1500, 6); // 向北
    expect(rayPolygonIntersection(origin, Math.PI, RECT)).toBeCloseTo(2000, 6); // 向西
  });

  it("clips rays through a concave notch without crossing walls", () => {
    const origin = { x: 1000, y: 2250 }; // L 形左上区域
    // 向东:先碰到凹角竖边 x=2000(距离 1000),而不是外墙 x=4000
    expect(rayPolygonIntersection(origin, 0, L_SHAPE)).toBeCloseTo(1000, 6);
    // 向东南偏下(朝向缺口内部):进入缺口区域,交凹角竖边 x=2000
    const theta = Math.atan2(-250, 1500); // 朝向 (2500, 2000) 缺口内一点
    const d = rayPolygonIntersection(origin, theta, L_SHAPE);
    expect(d).not.toBeNull();
    expect(d!).toBeCloseTo(1000 / Math.cos(theta), 3);
    // 正东南 45°:从凹角竖边左侧进入下部区域,穿出底边 y=0(距离 2250/sin45°)
    expect(rayPolygonIntersection(origin, -Math.PI / 4, L_SHAPE)).toBeCloseTo(
      2250 / Math.sin(Math.PI / 4),
      3,
    );
  });

  it("hits a corner vertex exactly once (min distance unaffected by duplicate edges)", () => {
    const origin = { x: 2000, y: 1500 }; // 矩形中心
    // 恰好朝向顶点 (4000,3000) 的角度:距离 = 矩形半对角线 2500
    const angle = Math.atan2(1500, 2000);
    const d = rayPolygonIntersection(origin, angle, RECT);
    expect(d).not.toBeNull();
    expect(d!).toBeCloseTo(2500, 3);
    // 东北 45°:不穿顶点,先交上边 y=3000(距离 1500/sin45°)
    expect(rayPolygonIntersection(origin, Math.PI / 4, RECT)).toBeCloseTo(
      1500 / Math.sin(Math.PI / 4),
      3,
    );
  });

  it("excludes zero-distance self-intersection when origin sits on an edge", () => {
    const origin = { x: 0, y: 1500 }; // 西边上
    // 向东:对边 x=4000
    expect(rayPolygonIntersection(origin, 0, RECT)).toBeCloseTo(4000, 6);
    // 向西:立即出房,零距离自交被 ε 排除 → 无交点
    expect(rayPolygonIntersection(origin, Math.PI, RECT)).toBeNull();
  });

  it("takes the near endpoint when the ray is collinear with an edge", () => {
    const origin = { x: 1000, y: 0 }; // 底边上
    // 沿底边向东:近端点 = 右下角 (4000,0),距离 3000
    expect(rayPolygonIntersection(origin, 0, RECT)).toBeCloseTo(3000, 6);
    // 沿底边向西:近端点 = 左下角 (0,0),距离 1000
    expect(rayPolygonIntersection(origin, Math.PI, RECT)).toBeCloseTo(1000, 6);
  });

  it("returns null when the ray points away from the polygon", () => {
    const origin = { x: 6000, y: 1500 }; // 多边形外
    expect(rayPolygonIntersection(origin, 0, RECT)).toBeNull(); // 向东,背向
    expect(rayPolygonIntersection(origin, Math.PI, RECT)).toBeCloseTo(2000, 6); // 向西,穿右墙
  });

  it("returns null for degenerate polygons", () => {
    expect(
      rayPolygonIntersection({ x: 0, y: 0 }, 0, [
        { x: 0, y: 0 },
        { x: 100, y: 0 },
      ]),
    ).toBeNull();
  });
});
