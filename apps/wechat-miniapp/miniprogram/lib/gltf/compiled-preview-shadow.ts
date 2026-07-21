/**
 * fire-and-forget 影子编译对账：失败只打脱敏日志，不打断轮询。
 */
import { adaptiveFovDeg, type CameraPreset } from "../floorplan/camera-presets";
import type { ThreeFurnitureItem, ThreeSceneData } from "../floorplan/three-scene";
import { FURNITURE_MODEL_FILES } from "./furniture-models";
import {
  adaptPreviewManifest,
  auditCompiledPreview,
  formatShadowAuditLog,
  type ShadowWall,
} from "./compiled-preview";
import {
  putScenePreviewArtifact,
  type CompiledPreviewArtifactResponse,
} from "../../services/api";

function downloadArrayBuffer(url: string): Promise<ArrayBuffer> {
  return new Promise((resolve, reject) => {
    wx.request({
      url,
      method: "GET",
      responseType: "arraybuffer",
      success: (res) => {
        if (res.statusCode >= 200 && res.statusCode < 300 && res.data) {
          resolve(res.data as ArrayBuffer);
          return;
        }
        reject(new Error(`download failed status=${res.statusCode}`));
      },
      fail: (err) => reject(err),
    });
  });
}

function toShadowWalls(sceneData: ThreeSceneData | null | undefined): ShadowWall[] {
  if (!sceneData) {
    return [];
  }
  return sceneData.walls.map((wall) => ({
    id: wall.id,
    sourceId: wall.sourceId,
    p0: { x: wall.p0.x, y: wall.p0.y },
    p1: { x: wall.p1.x, y: wall.p1.y },
    thickness: wall.thickness,
    bottom: wall.bottom,
    top: wall.top,
    openings: wall.openings.map((opening) => ({
      id: opening.id,
      t0: opening.t0,
      t1: opening.t1,
      bottom: opening.bottom,
      top: opening.top,
    })),
  }));
}

export async function runCompiledPreviewShadow(params: {
  jobId: string;
  sceneId: string;
  sceneData?: ThreeSceneData | null;
  furniture?: ThreeFurnitureItem[];
  camera?: CameraPreset | null;
}): Promise<void> {
  let artifact: CompiledPreviewArtifactResponse;
  try {
    artifact = await putScenePreviewArtifact(params.jobId, params.sceneId);
  } catch {
    // flag 关闭 / 编译失败：静默
    return;
  }

  try {
    const buffer = await downloadArrayBuffer(artifact.glb_url);
    const manifest = adaptPreviewManifest(artifact.manifest);
    const furnitureSlots = (params.furniture ?? [])
      .filter((item) => Boolean(item.slotId))
      .map((item) => ({
        slot_id: item.slotId as string,
        world_x_mm: item.worldX,
        world_z_mm: item.worldY,
        orientation_deg: item.orientationDeg,
        width_mm: item.widthMm,
        depth_mm: item.depthMm,
        height_mm: item.heightMm,
      }));
    const result = auditCompiledPreview({
      glbBuffer: buffer,
      manifest,
      expectedSceneSpecHash: artifact.scene_spec_content_hash,
      expectedGlbContentHash: artifact.glb_content_hash,
      walls: params.sceneData ? toShadowWalls(params.sceneData) : undefined,
      furnitureSlots,
      camera: params.camera
        ? {
            eyeXMm: params.camera.eyeXMm,
            eyeYMm: params.camera.eyeYMm,
            targetXMm: params.camera.targetXMm,
            targetYMm: params.camera.targetYMm,
            fovHorizontalDeg: adaptiveFovDeg(params.camera),
          }
        : null,
      hardcodedModelFiles: [...FURNITURE_MODEL_FILES],
    });
    console.info(formatShadowAuditLog(result));
  } catch (error) {
    console.info(
      JSON.stringify({
        kind: "compiled_preview_shadow_audit",
        ok: false,
        issue_count: 1,
        issues: [{ code: "shadow_runtime_error", message: String(error).slice(0, 120) }],
      }),
    );
  }
}
