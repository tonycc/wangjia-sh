import type { CameraPreset } from "./camera-presets";
import { adaptiveFovDeg } from "./camera-presets";
import { sha256Hex, sha256Text } from "../gltf/sha256";

export const CAMERA_VIEWPORT_CONTRACT_VERSION = "camera-viewport-v2";

export type ViewportSize = { height: number; width: number };

export type CameraViewportContract = {
  camera_hash: string;
  camera_preset_id: string;
  crop_policy: "none";
  display_size: ViewportSize;
  eye_mm: { x: number; y: number; z: number };
  far_mm: number;
  fov_horizontal_deg: number;
  hash_version: "camera-viewport-hash-v1";
  layout_revision: number;
  logical_viewport: ViewportSize;
  near_mm: number;
  preview_asset_id?: string | null;
  preview_content_hash?: string | null;
  provider_input: ViewportSize;
  requested_output: ViewportSize;
  resize_policy_version: string;
  structure_hash: string;
  target_mm: { x: number; y: number; z: number };
  up: { x: number; y: number; z: number };
  version: "camera-viewport-v2";
};

function fixed(value: number): string {
  return Number(value).toFixed(3);
}

function sizeKey(size: ViewportSize): string {
  return `${size.width}x${size.height}`;
}

export function cameraViewportHash(contract: CameraViewportContract): string {
  return sha256Text(JSON.stringify([
    contract.version,
    contract.hash_version,
    contract.camera_preset_id,
    fixed(contract.eye_mm.x),
    fixed(contract.eye_mm.y),
    fixed(contract.eye_mm.z),
    fixed(contract.target_mm.x),
    fixed(contract.target_mm.y),
    fixed(contract.target_mm.z),
    fixed(contract.up.x),
    fixed(contract.up.y),
    fixed(contract.up.z),
    fixed(contract.fov_horizontal_deg),
    fixed(contract.near_mm),
    fixed(contract.far_mm),
    sizeKey(contract.logical_viewport),
    sizeKey(contract.provider_input),
    sizeKey(contract.requested_output),
    sizeKey(contract.display_size),
    contract.resize_policy_version,
    contract.crop_policy,
    contract.structure_hash,
    contract.layout_revision,
  ]));
}

export function cameraFromViewport(
  contract: CameraViewportContract | null | undefined,
): CameraPreset | null {
  if (!contract) {
    return null;
  }
  return {
    eyeXMm: contract.eye_mm.x,
    eyeYMm: contract.eye_mm.z,
    targetXMm: contract.target_mm.x,
    targetYMm: contract.target_mm.z,
  };
}

export function viewportForCamera(
  base: CameraViewportContract,
  camera: CameraPreset,
): CameraViewportContract {
  const contract: CameraViewportContract = {
    ...base,
    camera_hash: "",
    eye_mm: {
      x: Math.round(camera.eyeXMm * 1000) / 1000,
      y: base.eye_mm.y,
      z: Math.round(camera.eyeYMm * 1000) / 1000,
    },
    target_mm: {
      x: Math.round(camera.targetXMm * 1000) / 1000,
      y: base.target_mm.y,
      z: Math.round(camera.targetYMm * 1000) / 1000,
    },
    fov_horizontal_deg: Math.round(adaptiveFovDeg(camera) * 1000) / 1000,
    preview_asset_id: null,
    preview_content_hash: null,
  };
  return { ...contract, camera_hash: cameraViewportHash(contract) };
}

export function localPreviewHash(path: string): Promise<string> {
  return new Promise((resolve, reject) => {
    wx.getFileSystemManager().readFile({
      filePath: path,
      success: (result) => {
        if (result.data instanceof ArrayBuffer) {
          resolve(sha256Hex(result.data));
          return;
        }
        reject(new Error("preview file is not binary"));
      },
      fail: reject,
    });
  });
}
