import { describe, expect, it } from "vitest";

import type { SpaceState } from "../miniprogram/lib/render-space";
import {
  cameraFromSceneParams,
  cameraKeyOf,
  isResultEligible,
} from "../miniprogram/lib/render-space";
import type { UserCamera } from "../miniprogram/lib/floorplan/camera-navigation";

const CAMERA_A: UserCamera = {
  eyeXMm: 3400,
  eyeYMm: 600,
  fovHorizontalDeg: 65,
  targetXMm: 1400,
  targetYMm: 2400,
};

function space(partial: {
  state?: SpaceState;
  imageUrl?: string;
  renderedCamera?: UserCamera | null;
}) {
  return {
    state: partial.state ?? ("done" as SpaceState),
    imageUrl: partial.imageUrl ?? "https://example.com/result.jpg",
    renderedCameraKind: "custom" as const,
    renderedCamera: partial.renderedCamera === undefined ? CAMERA_A : partial.renderedCamera,
  };
}

describe("isResultEligible", () => {
  it("requires done state and a non-empty image url", () => {
    expect(isResultEligible(space({ state: "rendering" }), CAMERA_A)).toBe(false);
    expect(isResultEligible(space({ state: "failed" }), CAMERA_A)).toBe(false);
    expect(isResultEligible(space({ imageUrl: "" }), CAMERA_A)).toBe(false);
    expect(isResultEligible(space({}), CAMERA_A)).toBe(true);
  });

  it("matches by camera fingerprint, not preset index", () => {
    // 同一预设索引,微调后指纹不同 → 不可展示(杜绝回看旧图)
    const fineTuned: UserCamera = { ...CAMERA_A, targetXMm: CAMERA_A.targetXMm + 350 };
    expect(isResultEligible(space({}), fineTuned)).toBe(false);
    // 指纹相等即可展示(与机位来自哪个预设无关)
    expect(isResultEligible(space({}), CAMERA_A)).toBe(true);
  });

  it("rejects empty rendered fingerprints for non-default kinds", () => {
    expect(
      isResultEligible(space({ renderedCamera: null }), CAMERA_A),
    ).toBe(false);
  });

  it("cameraKeyOf rounds coordinates to millimeters", () => {
    expect(cameraKeyOf(null)).toBe("");
    expect(cameraKeyOf({ ...CAMERA_A, eyeXMm: CAMERA_A.eyeXMm + 0.4 })).toBe(
      cameraKeyOf(CAMERA_A),
    );
  });

  it("treats optical FOV as part of the render-result identity", () => {
    expect(cameraKeyOf({ ...CAMERA_A, fovHorizontalDeg: 55 })).not.toBe(
      cameraKeyOf(CAMERA_A),
    );
    expect(
      isResultEligible(space({}), { ...CAMERA_A, fovHorizontalDeg: 55 }),
    ).toBe(false);
  });

  it("restores the submitted optical FOV from scene camera params", () => {
    expect(
      cameraFromSceneParams({
        eye: [3400, 600],
        fov_horizontal_deg: 57.4,
        target: [1400, 2400],
      }),
    ).toEqual({
      eyeXMm: 3400,
      eyeYMm: 600,
      fovHorizontalDeg: 57.4,
      targetXMm: 1400,
      targetYMm: 2400,
    });
    expect(
      cameraFromSceneParams({
        eye: [3400, 600],
        target: [1400, 2400],
      }),
    ).toBeNull();
    expect(
      cameraFromSceneParams({
        eye: [3400, 600],
        fovHorizontalDeg: 57.4,
        target: [1400, 2400],
      }),
    ).toBeNull();
    expect(
      cameraFromSceneParams({
        eye: [3400, 600],
        fov_horizontal_deg: 90,
        target: [1400, 2400],
      }),
    ).toBeNull();
  });
});
