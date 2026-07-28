import { describe, expect, it } from "vitest";

import type { SpaceState } from "../miniprogram/lib/render-space";
import {
  cameraKeyOf,
  isResultEligible,
} from "../miniprogram/lib/render-space";
import type { CameraPreset } from "../miniprogram/lib/floorplan/camera-presets";

const CAMERA_A: CameraPreset = { eyeXMm: 3400, eyeYMm: 600, targetXMm: 1400, targetYMm: 2400 };
const CAMERA_B: CameraPreset = { eyeXMm: 400, eyeYMm: 400, targetXMm: 2000, targetYMm: 1500 };

function space(partial: {
  state?: SpaceState;
  imageUrl?: string;
  renderedCameraKind?: "preset" | "custom" | "default";
  renderedCamera?: CameraPreset | null;
}) {
  return {
    state: partial.state ?? ("done" as SpaceState),
    imageUrl: partial.imageUrl ?? "https://example.com/result.jpg",
    renderedCameraKind: partial.renderedCameraKind ?? ("preset" as const),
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

  it("passes through for default-composition spaces without camera params", () => {
    expect(
      isResultEligible(space({ renderedCameraKind: "default", renderedCamera: null }), CAMERA_B),
    ).toBe(true);
  });

  it("matches by camera fingerprint, not preset index", () => {
    // 同一预设索引,微调后指纹不同 → 不可展示(杜绝回看旧图)
    const fineTuned: CameraPreset = { ...CAMERA_A, targetXMm: CAMERA_A.targetXMm + 350 };
    expect(isResultEligible(space({}), fineTuned)).toBe(false);
    // 指纹相等即可展示(与机位来自哪个预设无关)
    expect(isResultEligible(space({ renderedCameraKind: "custom" }), CAMERA_A)).toBe(true);
  });

  it("rejects empty rendered fingerprints for non-default kinds", () => {
    expect(
      isResultEligible(space({ renderedCameraKind: "preset", renderedCamera: null }), CAMERA_A),
    ).toBe(false);
  });

  it("cameraKeyOf rounds coordinates to millimeters", () => {
    expect(cameraKeyOf(null)).toBe("");
    expect(cameraKeyOf({ ...CAMERA_A, eyeXMm: CAMERA_A.eyeXMm + 0.4 })).toBe(
      cameraKeyOf(CAMERA_A),
    );
  });
});
