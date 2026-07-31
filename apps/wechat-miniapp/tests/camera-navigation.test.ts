import { describe, expect, it } from "vitest";

import {
  cameraAtRelativeYaw,
  horizontalFovForOpticalScale,
  isUserCameraSafe,
  opticalScaleForHorizontalFov,
  roomNavigationStartCamera,
  sightlineStaysInsidePolygon,
  visibleBathroomFixtureKinds,
} from "../miniprogram/lib/floorplan/camera-navigation";

const room = [
  { x: 0, y: 0 },
  { x: 5000, y: 0 },
  { x: 5000, y: 4000 },
  { x: 0, y: 4000 },
];

describe("用户相机安全校验", () => {
  it("只生成一个安全的导航起点", () => {
    const camera = roomNavigationStartCamera(room);
    expect(camera).not.toBeNull();
    expect(isUserCameraSafe(camera!, room)).toBe(true);
  });

  it("狭长卫生间默认视角同时纳入马桶、洗手台和淋浴区", () => {
    const bathroom = [
      { x: 0, y: 0 },
      { x: 2000, y: 0 },
      { x: 2000, y: 4800 },
      { x: 0, y: 4800 },
    ];
    const fixtures = [
      {
        areaMm2: 400 * 700,
        widthMm: 400,
        depthMm: 700,
        heightMm: 750,
        name: "马桶",
        frontDeg: 180,
        xMm: 1600,
        yMm: 300,
      },
      {
        areaMm2: 800 * 500,
        widthMm: 800,
        depthMm: 500,
        heightMm: 800,
        name: "洗手台",
        frontDeg: 180,
        xMm: 1700,
        yMm: 1000,
      },
      {
        areaMm2: 900 * 900,
        widthMm: 900,
        depthMm: 900,
        heightMm: 2000,
        name: "淋浴",
        frontDeg: 180,
        xMm: 1500,
        yMm: 1850,
      },
    ];

    const camera = roomNavigationStartCamera(bathroom, fixtures);

    expect(camera).not.toBeNull();
    expect(camera!.eyeXMm).toBeLessThan(camera!.targetXMm);
    expect(camera!.eyeYMm).toBeGreaterThan(3000);
    expect(isUserCameraSafe(camera!, bathroom, fixtures)).toBe(true);
    expect(
      visibleBathroomFixtureKinds(camera!, bathroom, fixtures),
    ).toEqual(["toilet", "basin", "shower"]);
  });

  it("狭长卫生间优先避开高柜遮挡并保留三类卫浴设施", () => {
    const bathroom = [
      { x: 0, y: 0 },
      { x: 2200, y: 0 },
      { x: 2200, y: 5000 },
      { x: 0, y: 5000 },
    ];
    const fixtures = [
      {
        areaMm2: 400 * 700,
        widthMm: 400,
        depthMm: 700,
        heightMm: 750,
        name: "马桶",
        frontDeg: 180,
        xMm: 1700,
        yMm: 450,
      },
      {
        areaMm2: 800 * 500,
        widthMm: 800,
        depthMm: 500,
        heightMm: 800,
        name: "洗手台",
        frontDeg: 180,
        xMm: 1750,
        yMm: 1250,
      },
      {
        areaMm2: 900 * 900,
        widthMm: 900,
        depthMm: 900,
        heightMm: 2000,
        name: "淋浴区",
        frontDeg: 180,
        xMm: 1650,
        yMm: 2150,
      },
    ];
    const cabinet = {
      areaMm2: 500 * 700,
      widthMm: 500,
      depthMm: 700,
      heightMm: 2200,
      name: "高柜",
      frontDeg: 90,
      xMm: 650,
      yMm: 2900,
    };
    const blockedCamera = {
      eyeXMm: 440,
      eyeYMm: 4000,
      fovHorizontalDeg: 65,
      targetXMm: 1700,
      targetYMm: 1283,
    };

    expect(
      visibleBathroomFixtureKinds(
        blockedCamera,
        bathroom,
        [...fixtures, cabinet],
      ).length,
    ).toBeLessThan(3);

    const camera = roomNavigationStartCamera(
      bathroom,
      [...fixtures, cabinet],
    );
    expect(camera).not.toBeNull();
    expect(isUserCameraSafe(
      camera!,
      bathroom,
      [...fixtures, cabinet],
    )).toBe(true);
    expect(
      visibleBathroomFixtureKinds(
        camera!,
        bathroom,
        [...fixtures, cabinet],
      ),
    ).toEqual(["toilet", "basin", "shower"]);
  });

  it("允许视线穿过透明淋浴房，但仍阻止穿过高柜", () => {
    const camera = {
      eyeXMm: 500,
      eyeYMm: 2000,
      fovHorizontalDeg: 65,
      targetXMm: 4500,
      targetYMm: 2000,
    };
    const tallItem = {
      areaMm2: 1_000_000,
      widthMm: 1000,
      depthMm: 1000,
      heightMm: 2000,
      xMm: 2500,
      yMm: 2000,
    };

    expect(
      isUserCameraSafe(camera, room, [{ ...tallItem, name: "淋浴" }]),
    ).toBe(true);
    expect(
      isUserCameraSafe(camera, room, [{ ...tallItem, name: "衣柜" }]),
    ).toBe(false);
  });

  it("拒绝越墙和钻入家具的相机", () => {
    expect(
      isUserCameraSafe(
        {
          eyeXMm: -100,
          eyeYMm: 1000,
          fovHorizontalDeg: 65,
          targetXMm: 2500,
          targetYMm: 2000,
        },
        room,
      ),
    ).toBe(false);
    expect(
      isUserCameraSafe(
        {
          eyeXMm: 1000,
          eyeYMm: 1000,
          fovHorizontalDeg: 65,
          targetXMm: 3000,
          targetYMm: 2000,
        },
        room,
        [{
          areaMm2: 1_000_000,
          widthMm: 1000,
          depthMm: 1000,
          heightMm: 900,
          xMm: 1000,
          yMm: 1000,
        }],
      ),
    ).toBe(false);
  });

  it("凹形房间中拒绝穿出房间的视线", () => {
    const concave = [
      { x: 0, y: 0 },
      { x: 4000, y: 0 },
      { x: 4000, y: 1500 },
      { x: 1500, y: 1500 },
      { x: 1500, y: 4000 },
      { x: 0, y: 4000 },
    ];
    expect(
      sightlineStaysInsidePolygon(
        { x: 500, y: 3500 },
        { x: 3500, y: 500 },
        concave,
      ),
    ).toBe(false);
  });

  it("保持眼位不变并可连续旋转一整圈", () => {
    const initial = {
      eyeXMm: 2500,
      eyeYMm: 2000,
      fovHorizontalDeg: 65,
      targetXMm: 4500,
      targetYMm: 2000,
    };
    const quarterTurn = cameraAtRelativeYaw(initial, 90);
    const halfTurn = cameraAtRelativeYaw(initial, 180);
    const fullTurn = cameraAtRelativeYaw(initial, 360);

    expect(quarterTurn.eyeXMm).toBe(initial.eyeXMm);
    expect(quarterTurn.eyeYMm).toBe(initial.eyeYMm);
    expect(quarterTurn.targetXMm).toBeCloseTo(2500);
    expect(quarterTurn.targetYMm).toBeGreaterThan(initial.eyeYMm);
    expect(halfTurn.targetXMm).toBeLessThan(initial.eyeXMm);
    expect(fullTurn.targetXMm).toBeCloseTo(initial.targetXMm);
    expect(fullTurn.targetYMm).toBeCloseTo(initial.targetYMm);
    expect(fullTurn.fovHorizontalDeg).toBe(65);
  });

  it("转向近墙时保留视线长度并由安全校验阻止提交", () => {
    const nearWall = cameraAtRelativeYaw(
      {
        eyeXMm: 400,
        eyeYMm: 2000,
        fovHorizontalDeg: 65,
        targetXMm: 2400,
        targetYMm: 2000,
      },
      180,
    );

    expect(nearWall.targetXMm).toBeCloseTo(-1600);
    expect(isUserCameraSafe(nearWall, room)).toBe(false);
  });

  it("maps pinch gestures to a bounded optical FOV", () => {
    const defaultScale = opticalScaleForHorizontalFov(65);
    expect(defaultScale).toBeCloseTo(1);
    expect(horizontalFovForOpticalScale(defaultScale * 2)).toBe(50);
    expect(horizontalFovForOpticalScale(defaultScale * 0.5)).toBe(74);
    expect(
      horizontalFovForOpticalScale(opticalScaleForHorizontalFov(57)),
    ).toBeCloseTo(57, 1);
  });
});
