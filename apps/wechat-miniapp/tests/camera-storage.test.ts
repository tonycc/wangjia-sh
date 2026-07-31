import { beforeEach, describe, expect, it, vi } from "vitest";

import type { UserCamera } from "../miniprogram/lib/floorplan/camera-navigation";
import {
  CAMERA_STORAGE_PREFIX,
  cameraStorageScope,
  readStoredCameras,
  selectedCameraForSpace,
  type SpaceCore,
  type StructureLayoutResult,
} from "../miniprogram/lib/render-space";

const roomPolygon = [
  { x: 0, y: 0 },
  { x: 6000, y: 0 },
  { x: 6000, y: 4000 },
  { x: 0, y: 4000 },
];
const preset: UserCamera = {
  eyeXMm: 1000,
  eyeYMm: 1000,
  fovHorizontalDeg: 65,
  targetXMm: 5000,
  targetYMm: 3000,
};
const blockedCamera: UserCamera = {
  eyeXMm: 1000,
  eyeYMm: 2000,
  fovHorizontalDeg: 65,
  targetXMm: 5000,
  targetYMm: 2000,
};
const space: SpaceCore = {
  areaText: "24.0㎡",
  cameraObstacles: [],
  furniturePoints: [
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
  ],
  initialCamera: preset,
  label: "次卧",
  roomId: "bedroom",
  worldPolygon: roomPolygon,
};

describe("render-space camera persistence", () => {
  beforeEach(() => {
    vi.unstubAllGlobals();
  });

  it("binds cache identity to snapshot, structure hash, and layout revision", () => {
    const layout = {
      structure_snapshot_id: "snapshot-1",
      structure_hash: "hash-1",
      layout_revision: 3,
    } as StructureLayoutResult;

    expect(cameraStorageScope("plan-1", layout)).toBe(
      "plan-1:snapshot-1:hash-1:3",
    );
    expect(
      cameraStorageScope("plan-1", {
        ...layout,
        layout_revision: 4,
      }),
    ).not.toBe(cameraStorageScope("plan-1", layout));
  });

  it("uses a new cache namespace for cameras that include optical FOV", () => {
    expect(CAMERA_STORAGE_PREFIX).toBe("render-space-cameras:v11:");
  });

  it("uses the navigation start when no user camera was restored", () => {
    expect(selectedCameraForSpace(space, {})).toEqual(preset);
  });

  it("drops a cached camera whose sightline is now blocked by furniture", () => {
    vi.stubGlobal("wx", {
      getStorageSync: vi.fn(() => ({ bedroom: blockedCamera })),
    });

    expect(readStoredCameras("scope-1", [space])).toEqual({});
  });

  it("does not restore legacy cached cameras without optical FOV", () => {
    vi.stubGlobal("wx", {
      getStorageSync: vi.fn(() => ({
        bedroom: {
          eyeXMm: 1000,
          eyeYMm: 1000,
          targetXMm: 5000,
          targetYMm: 3000,
        },
      })),
    });

    expect(readStoredCameras("scope-1", [space])).toEqual({});
  });
});
