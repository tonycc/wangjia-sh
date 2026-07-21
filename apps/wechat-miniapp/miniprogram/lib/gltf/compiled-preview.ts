/**
 * COMPILER-001：compiled preview GLB 轻量检查与 manifest 影子对账（不进可见 scene）。
 */

import type { PreviewManifestV1 } from "../../services/api";
import { sha256Hex } from "./sha256";
import { decodeUtf8 } from "./utf8";

export type PreviewManifestNode = {
  semantic_id: string;
  kind: string;
  glb_node_name: string;
  world_x_mm: number;
  world_y_mm: number;
  world_z_mm: number;
  width_mm?: number | null;
  depth_mm?: number | null;
  height_mm?: number | null;
  orientation_deg?: number | null;
  extras?: Record<string, unknown>;
};

export type PreviewManifest = {
  scene_spec_content_hash: string;
  glb_content_hash: string;
  compiler_version: string;
  nodes: PreviewManifestNode[];
  furniture_bindings: Array<{
    slot_id: string;
    status: string;
    reason_code?: string | null;
    design_asset_code?: string | null;
    preview_lod?: { uri: string } | null;
  }>;
  material_bindings?: Array<{
    slot: string;
    status: string;
    reason_code?: string | null;
    code?: string | null;
  }>;
  issues?: Array<{
    code: string;
    severity?: string;
    message: string;
    subject_id?: string | null;
  }>;
  camera: {
    eye_mm: number[];
    target_mm: number[];
    fov_horizontal_deg: number;
  };
};

/** 将 OpenAPI 生成的 PreviewManifestV1 适配为影子审计输入（显式字段，无 unknown 强转）。 */
export function adaptPreviewManifest(manifest: PreviewManifestV1): PreviewManifest {
  const camera = manifest.camera as {
    eye_mm?: number[];
    target_mm?: number[];
    fov_horizontal_deg?: number;
  };
  return {
    scene_spec_content_hash: manifest.scene_spec_content_hash,
    glb_content_hash: manifest.glb_content_hash,
    compiler_version: manifest.compiler_version,
    nodes: (manifest.nodes ?? []).map((node) => ({
      semantic_id: node.semantic_id,
      kind: node.kind,
      glb_node_name: node.glb_node_name,
      world_x_mm: node.world_x_mm,
      world_y_mm: node.world_y_mm,
      world_z_mm: node.world_z_mm,
      width_mm: node.width_mm,
      depth_mm: node.depth_mm,
      height_mm: node.height_mm,
      orientation_deg: node.orientation_deg,
      extras: node.extras ?? {},
    })),
    furniture_bindings: (manifest.furniture_bindings ?? []).map((binding) => ({
      slot_id: binding.slot_id,
      status: binding.status,
      reason_code: binding.reason_code,
      design_asset_code: binding.design_asset_code,
      preview_lod: binding.preview_lod
        ? { uri: binding.preview_lod.uri }
        : null,
    })),
    material_bindings: (manifest.material_bindings ?? []).map((binding) => ({
      slot: binding.slot,
      status: binding.status,
      reason_code: binding.reason_code,
      code: binding.code,
    })),
    issues: (manifest.issues ?? []).map((issue) => ({
      code: issue.code,
      severity: issue.severity,
      message: issue.message,
      subject_id: issue.subject_id,
    })),
    camera: {
      eye_mm: Array.isArray(camera.eye_mm) ? camera.eye_mm : [0, 0, 0],
      target_mm: Array.isArray(camera.target_mm) ? camera.target_mm : [0, 0, 0],
      fov_horizontal_deg: Number(camera.fov_horizontal_deg ?? 60),
    },
  };
}

export type ShadowWallOpening = {
  id: string;
  t0: number;
  t1: number;
  bottom: number;
  top: number;
};

export type ShadowWall = {
  id: string;
  sourceId: string;
  p0: { x: number; y: number };
  p1: { x: number; y: number };
  thickness: number;
  bottom: number;
  top: number;
  openings: ShadowWallOpening[];
};

export type ShadowCamera = {
  eyeXMm: number;
  eyeYMm: number;
  targetXMm: number;
  targetYMm: number;
  eyeHeightMm?: number;
  targetHeightMm?: number;
  fovHorizontalDeg?: number;
};

export type ShadowAuditIssue = {
  code: string;
  message: string;
  subject_id?: string;
};

export type ShadowAuditResult = {
  /** 几何/完整性/绑定均无问题才为 true；unresolved 不得伪装为通过。 */
  ok: boolean;
  /** 资产绑定是否全部 resolved 且无 compiler issues。 */
  completeness_ok: boolean;
  issues: ShadowAuditIssue[];
  resolved_asset_codes: string[];
  hardcoded_diff_codes: string[];
  unresolved_furniture_slots: string[];
  unresolved_pbr_slots: string[];
  compiler_issue_codes: string[];
};

function emptyAuditResult(issues: ShadowAuditIssue[] = []): ShadowAuditResult {
  return {
    ok: false,
    completeness_ok: false,
    issues,
    resolved_asset_codes: [],
    hardcoded_diff_codes: [],
    unresolved_furniture_slots: [],
    unresolved_pbr_slots: [],
    compiler_issue_codes: [],
  };
}

const GLB_MAGIC = 0x46546c67;
const JSON_CHUNK = 0x4e4f534a;
const POS_EPS_MM = 80;
const SIZE_EPS_MM = 80;
/** SceneSpec 洞口竖向 vs 结构快照 curve3d 常见约 100mm 系统差，单独放宽避免假阳性。 */
const OPENING_HEIGHT_EPS_MM = 150;
const ANGLE_EPS_DEG = 5;
const DEFAULT_INTERIOR_EYE_HEIGHT_MM = 1500;

function readU32(view: DataView, offset: number): number {
  return view.getUint32(offset, true);
}

export function inspectGlbHeader(buffer: ArrayBuffer): {
  ok: boolean;
  issues: ShadowAuditIssue[];
  json?: Record<string, unknown>;
} {
  const issues: ShadowAuditIssue[] = [];
  if (buffer.byteLength < 12) {
    return { ok: false, issues: [{ code: "glb_too_short", message: "glb shorter than header" }] };
  }
  const view = new DataView(buffer);
  const magic = readU32(view, 0);
  const version = readU32(view, 4);
  const length = readU32(view, 8);
  if (magic !== GLB_MAGIC || version !== 2) {
    issues.push({ code: "glb_header_invalid", message: `magic/version ${magic}/${version}` });
  }
  if (length !== buffer.byteLength) {
    issues.push({
      code: "glb_length_mismatch",
      message: `declared=${length} actual=${buffer.byteLength}`,
    });
  }
  if (issues.length) {
    return { ok: false, issues };
  }
  if (buffer.byteLength < 20) {
    return {
      ok: false,
      issues: [{ code: "glb_truncated", message: "glb shorter than JSON chunk header" }],
    };
  }
  const chunkLen = readU32(view, 12);
  const chunkType = readU32(view, 16);
  if (chunkType !== JSON_CHUNK) {
    return {
      ok: false,
      issues: [{ code: "glb_json_chunk_missing", message: "first chunk is not JSON" }],
    };
  }
  if (chunkLen % 4 !== 0 || 20 + chunkLen > length || 20 + chunkLen > buffer.byteLength) {
    return {
      ok: false,
      issues: [{
        code: "glb_json_chunk_truncated",
        message: `json chunk out of bounds len=${chunkLen}`,
      }],
    };
  }
  const jsonBytes = new Uint8Array(buffer, 20, chunkLen);
  let end = jsonBytes.length;
  while (end > 0 && jsonBytes[end - 1] === 0x20) {
    end -= 1;
  }
  const text = decodeUtf8(jsonBytes.subarray(0, end));
  try {
    const json = JSON.parse(text) as Record<string, unknown>;
    return { ok: true, issues: [], json };
  } catch (error) {
    return {
      ok: false,
      issues: [{ code: "glb_json_parse_failed", message: String(error) }],
    };
  }
}

function pointSegDistance(
  point: { x: number; y: number },
  a: { x: number; y: number },
  b: { x: number; y: number },
): number {
  const dx = b.x - a.x;
  const dy = b.y - a.y;
  const lenSq = dx * dx + dy * dy;
  if (lenSq < 1e-6) {
    return Math.hypot(point.x - a.x, point.y - a.y);
  }
  const t = Math.max(
    0,
    Math.min(1, ((point.x - a.x) * dx + (point.y - a.y) * dy) / lenSq),
  );
  return Math.hypot(point.x - (a.x + t * dx), point.y - (a.y + t * dy));
}

function wallLengthMm(wall: ShadowWall): number {
  return Math.hypot(wall.p1.x - wall.p0.x, wall.p1.y - wall.p0.y);
}

function projectWallT(
  point: { x: number; y: number },
  wall: ShadowWall,
): number {
  const dx = wall.p1.x - wall.p0.x;
  const dy = wall.p1.y - wall.p0.y;
  const len = Math.hypot(dx, dy);
  if (len < 1e-6) {
    return 0;
  }
  return ((point.x - wall.p0.x) * dx + (point.y - wall.p0.y) * dy) / len;
}

/** 水平区间并集总长度（竖向分带共享同一水平投影时只计一次）。 */
function mergeIntervalLength(intervals: Array<[number, number]>): number {
  if (!intervals.length) {
    return 0;
  }
  const sorted = [...intervals].sort((left, right) => left[0] - right[0]);
  let total = 0;
  let cur0 = sorted[0][0];
  let cur1 = sorted[0][1];
  for (let i = 1; i < sorted.length; i += 1) {
    const [start, end] = sorted[i];
    if (start <= cur1 + 1e-3) {
      cur1 = Math.max(cur1, end);
      continue;
    }
    total += Math.max(0, cur1 - cur0);
    cur0 = start;
    cur1 = end;
  }
  total += Math.max(0, cur1 - cur0);
  return total;
}

function auditWallsAndOpenings(
  manifest: PreviewManifest,
  walls: ShadowWall[],
  issues: ShadowAuditIssue[],
): void {
  const wallSolids = manifest.nodes.filter((node) => node.kind === "wall_solid");
  const expectedIds = new Set(walls.map((wall) => wall.sourceId));
  const manifestIds = new Set(wallSolids.map((node) => node.semantic_id));

  for (const sourceId of expectedIds) {
    if (!manifestIds.has(sourceId)) {
      issues.push({
        code: "wall_missing_in_manifest",
        message: `expected wall ${sourceId} missing from compiled wall_solid nodes`,
        subject_id: sourceId,
      });
    }
  }
  for (const semanticId of manifestIds) {
    if (!expectedIds.has(semanticId)) {
      issues.push({
        code: "wall_unexpected_in_manifest",
        message: `compiled wall ${semanticId} not in expected ThreeScene walls`,
        subject_id: semanticId,
      });
    }
  }

  for (const wall of walls) {
    const solids = wallSolids.filter((node) => node.semantic_id === wall.sourceId);
    if (!solids.length) {
      continue;
    }
    const expectedLen = wallLengthMm(wall);
    // 按段投影为水平区间后求并集，避免窗台/过梁竖向分带重复累计
    const intervals: Array<[number, number]> = [];
    for (const solid of solids) {
      const point = { x: solid.world_x_mm, y: solid.world_z_mm };
      if (pointSegDistance(point, wall.p0, wall.p1) > POS_EPS_MM + wall.thickness) {
        continue;
      }
      const midT = projectWallT(point, wall);
      const half = (solid.width_mm ?? 0) * 0.5;
      intervals.push([midT - half, midT + half]);
    }
    // 窗台/过梁与洞口共享水平投影，并集应覆盖整段墙长（勿再叠加 openingWidth）
    const coveredLen = mergeIntervalLength(intervals);
    if (Math.abs(coveredLen - expectedLen) > SIZE_EPS_MM) {
      issues.push({
        code: "wall_length_mismatch",
        message: `wall ${wall.sourceId} length drift union(solids) vs three`,
        subject_id: wall.sourceId,
      });
    }
    for (const solid of solids) {
      if (
        solid.depth_mm != null
        && Math.abs(solid.depth_mm - wall.thickness) > SIZE_EPS_MM
      ) {
        issues.push({
          code: "wall_thickness_mismatch",
          message: `wall ${wall.sourceId} thickness drift`,
          subject_id: wall.sourceId,
        });
        break;
      }
    }
    const maxTop = Math.max(
      ...solids.map((node) => node.world_y_mm + (node.height_mm ?? 0) * 0.5),
    );
    if (Math.abs(maxTop - wall.top) > SIZE_EPS_MM) {
      issues.push({
        code: "wall_height_mismatch",
        message: `wall ${wall.sourceId} height drift`,
        subject_id: wall.sourceId,
      });
    }
  }

  const openingNodes = manifest.nodes.filter((node) => node.kind === "opening_proxy");
  const threeOpenings = walls.flatMap((wall) =>
    wall.openings.map((opening) => ({ wall, opening })),
  );
  const expectedOpeningIds = new Set(threeOpenings.map((row) => row.opening.id));
  const manifestOpeningIds = new Set(openingNodes.map((node) => node.semantic_id));

  for (const openingId of expectedOpeningIds) {
    if (!manifestOpeningIds.has(openingId)) {
      issues.push({
        code: "opening_missing_in_manifest",
        message: `expected opening ${openingId} missing from compiled nodes`,
        subject_id: openingId,
      });
    }
  }
  for (const openingId of manifestOpeningIds) {
    if (!expectedOpeningIds.has(openingId)) {
      issues.push({
        code: "opening_unexpected_in_manifest",
        message: `compiled opening ${openingId} not in ThreeSceneData`,
        subject_id: openingId,
      });
    }
  }

  for (const { wall, opening } of threeOpenings) {
    const node = openingNodes.find((item) => item.semantic_id === opening.id);
    if (!node) {
      continue;
    }
    const hostRaw = node.extras?.host_wall_id;
    const host = hostRaw == null || hostRaw === "" ? "" : String(hostRaw);
    if (!host) {
      issues.push({
        code: "opening_host_missing",
        message: `opening ${opening.id} missing host_wall_id`,
        subject_id: opening.id,
      });
    } else if (host !== wall.sourceId) {
      issues.push({
        code: "opening_host_mismatch",
        message: `opening ${opening.id} host ${host} != three wall ${wall.sourceId}`,
        subject_id: opening.id,
      });
    }
    const width = Math.abs(opening.t1 - opening.t0);
    if (node.width_mm == null) {
      issues.push({
        code: "opening_width_missing",
        message: `opening width missing for ${opening.id}`,
        subject_id: opening.id,
      });
    } else if (Math.abs(node.width_mm - width) > SIZE_EPS_MM) {
      issues.push({
        code: "opening_width_mismatch",
        message: `opening width drift for ${opening.id}`,
        subject_id: opening.id,
      });
    }
    const height = Math.abs(opening.top - opening.bottom);
    if (node.height_mm == null) {
      issues.push({
        code: "opening_height_missing",
        message: `opening height missing for ${opening.id}`,
        subject_id: opening.id,
      });
    } else if (Math.abs(node.height_mm - height) > OPENING_HEIGHT_EPS_MM) {
      issues.push({
        code: "opening_height_mismatch",
        message: `opening height drift for ${opening.id}`,
        subject_id: opening.id,
      });
    }
    const midY = (opening.bottom + opening.top) * 0.5;
    if (Math.abs(node.world_y_mm - midY) > POS_EPS_MM) {
      issues.push({
        code: "opening_vertical_mismatch",
        message: `opening vertical drift for ${opening.id}`,
        subject_id: opening.id,
      });
    }
    const midT = (opening.t0 + opening.t1) * 0.5;
    const wallLen = wallLengthMm(wall);
    const ux = wallLen > 1e-6 ? (wall.p1.x - wall.p0.x) / wallLen : 0;
    const uy = wallLen > 1e-6 ? (wall.p1.y - wall.p0.y) / wallLen : 0;
    const expectedX = wall.p0.x + ux * midT;
    const expectedZ = wall.p0.y + uy * midT;
    if (
      Math.abs(node.world_x_mm - expectedX) > POS_EPS_MM
      || Math.abs(node.world_z_mm - expectedZ) > POS_EPS_MM
    ) {
      issues.push({
        code: "opening_pose_mismatch",
        message: `opening planar drift for ${opening.id}`,
        subject_id: opening.id,
      });
    }
  }
}

function auditCamera(
  manifest: PreviewManifest,
  camera: ShadowCamera,
  issues: ShadowAuditIssue[],
): void {
  const eyeHeight = camera.eyeHeightMm ?? DEFAULT_INTERIOR_EYE_HEIGHT_MM;
  const targetHeight = camera.targetHeightMm ?? eyeHeight * 0.8;
  const eye = manifest.camera.eye_mm;
  const target = manifest.camera.target_mm;
  if (
    Math.abs(eye[0] - camera.eyeXMm) > POS_EPS_MM
    || Math.abs(eye[2] - camera.eyeYMm) > POS_EPS_MM
    || Math.abs(eye[1] - eyeHeight) > POS_EPS_MM
  ) {
    issues.push({
      code: "camera_eye_mismatch",
      message: "manifest camera eye drifts from submitted preset",
    });
  }
  if (
    Math.abs(target[0] - camera.targetXMm) > POS_EPS_MM
    || Math.abs(target[2] - camera.targetYMm) > POS_EPS_MM
    || Math.abs(target[1] - targetHeight) > POS_EPS_MM
  ) {
    issues.push({
      code: "camera_target_mismatch",
      message: "manifest camera target drifts from submitted preset",
    });
  }
  if (
    camera.fovHorizontalDeg != null
    && Math.abs(manifest.camera.fov_horizontal_deg - camera.fovHorizontalDeg) > ANGLE_EPS_DEG
  ) {
    issues.push({
      code: "camera_fov_mismatch",
      message: "manifest camera fov drifts from submitted preset",
    });
  }
}

export function auditCompiledPreview(params: {
  glbBuffer: ArrayBuffer;
  manifest: PreviewManifest;
  expectedSceneSpecHash?: string | null;
  expectedGlbContentHash?: string | null;
  walls?: ShadowWall[];
  furnitureSlots?: Array<{
    slot_id: string;
    world_x_mm: number;
    world_z_mm: number;
    orientation_deg: number;
    width_mm: number;
    depth_mm: number;
    height_mm: number;
  }>;
  camera?: ShadowCamera | null;
  hardcodedModelFiles?: string[];
}): ShadowAuditResult {
  const issues: ShadowAuditIssue[] = [];
  const inspected = inspectGlbHeader(params.glbBuffer);
  issues.push(...inspected.issues);
  if (!inspected.ok || !inspected.json) {
    return emptyAuditResult(issues);
  }

  const actualGlbHash = sha256Hex(params.glbBuffer);
  const expectedGlbHash = params.expectedGlbContentHash ?? params.manifest.glb_content_hash;
  if (expectedGlbHash && actualGlbHash !== expectedGlbHash) {
    issues.push({
      code: "glb_content_hash_mismatch",
      message: "downloaded glb sha256 != expected glb_content_hash",
    });
  }
  if (
    params.manifest.glb_content_hash
    && expectedGlbHash
    && params.manifest.glb_content_hash !== expectedGlbHash
  ) {
    issues.push({
      code: "glb_hash_manifest_api_mismatch",
      message: "manifest.glb_content_hash != API/expected hash",
    });
  }

  const asset = inspected.json.asset as { extras?: Record<string, unknown> } | undefined;
  const extras = asset?.extras ?? {};
  const glbHash = String(extras.scene_spec_content_hash ?? "");
  if (glbHash !== params.manifest.scene_spec_content_hash) {
    issues.push({
      code: "scene_spec_hash_mismatch",
      message: "glb extras hash != manifest.scene_spec_content_hash",
    });
  }
  if (
    params.expectedSceneSpecHash
    && params.expectedSceneSpecHash !== params.manifest.scene_spec_content_hash
  ) {
    issues.push({
      code: "expected_scene_spec_hash_mismatch",
      message: "manifest hash != expected SceneSpec hash",
    });
  }

  const nodeNames = new Set(
    ((inspected.json.nodes as Array<{ name?: string }> | undefined) ?? [])
      .map((node) => node.name)
      .filter((name): name is string => Boolean(name)),
  );
  for (const node of params.manifest.nodes) {
    if (!nodeNames.has(node.glb_node_name)) {
      issues.push({
        code: "missing_glb_node",
        message: `manifest node ${node.glb_node_name} missing in glb`,
        subject_id: node.semantic_id,
      });
    }
  }

  if (params.walls != null) {
    auditWallsAndOpenings(params.manifest, params.walls, issues);
  }

  if (params.furnitureSlots != null) {
    const furnitureProxies = params.manifest.nodes.filter(
      (item) => item.kind === "furniture_proxy",
    );
    const expectedIds = new Set(params.furnitureSlots.map((slot) => slot.slot_id));
    const manifestCounts = new Map<string, number>();
    for (const node of furnitureProxies) {
      manifestCounts.set(node.semantic_id, (manifestCounts.get(node.semantic_id) ?? 0) + 1);
    }
    for (const slotId of expectedIds) {
      if (!manifestCounts.has(slotId)) {
        issues.push({
          code: "furniture_node_missing",
          message: `no furniture proxy for ${slotId}`,
          subject_id: slotId,
        });
      }
    }
    for (const [slotId, count] of manifestCounts) {
      if (!expectedIds.has(slotId)) {
        issues.push({
          code: "furniture_unexpected_in_manifest",
          message: `compiled furniture ${slotId} not in expected ThreeScene slots`,
          subject_id: slotId,
        });
      }
      if (count > 1) {
        issues.push({
          code: "furniture_duplicate_in_manifest",
          message: `furniture proxy ${slotId} appears ${count} times`,
          subject_id: slotId,
        });
      }
    }

    for (const slot of params.furnitureSlots) {
      const node = furnitureProxies.find((item) => item.semantic_id === slot.slot_id);
      if (!node) {
        continue;
      }
      if (
        Math.abs(node.world_x_mm - slot.world_x_mm) > POS_EPS_MM
        || Math.abs(node.world_z_mm - slot.world_z_mm) > POS_EPS_MM
      ) {
        issues.push({
          code: "furniture_pose_mismatch",
          message: `pose drift for ${slot.slot_id}`,
          subject_id: slot.slot_id,
        });
      }
      if (node.orientation_deg == null) {
        issues.push({
          code: "furniture_orientation_missing",
          message: `orientation missing for ${slot.slot_id}`,
          subject_id: slot.slot_id,
        });
      } else if (Math.abs(node.orientation_deg - slot.orientation_deg) > ANGLE_EPS_DEG) {
        issues.push({
          code: "furniture_orientation_mismatch",
          message: `orientation drift for ${slot.slot_id}`,
          subject_id: slot.slot_id,
        });
      }
      if (node.width_mm == null) {
        issues.push({
          code: "furniture_width_missing",
          message: `width missing for ${slot.slot_id}`,
          subject_id: slot.slot_id,
        });
      } else if (Math.abs(node.width_mm - slot.width_mm) > SIZE_EPS_MM) {
        issues.push({
          code: "furniture_width_mismatch",
          message: `width drift for ${slot.slot_id}`,
          subject_id: slot.slot_id,
        });
      }
      if (node.depth_mm == null) {
        issues.push({
          code: "furniture_depth_missing",
          message: `depth missing for ${slot.slot_id}`,
          subject_id: slot.slot_id,
        });
      } else if (Math.abs(node.depth_mm - slot.depth_mm) > SIZE_EPS_MM) {
        issues.push({
          code: "furniture_depth_mismatch",
          message: `depth drift for ${slot.slot_id}`,
          subject_id: slot.slot_id,
        });
      }
      if (node.height_mm == null) {
        issues.push({
          code: "furniture_height_missing",
          message: `height missing for ${slot.slot_id}`,
          subject_id: slot.slot_id,
        });
      } else if (Math.abs(node.height_mm - slot.height_mm) > SIZE_EPS_MM) {
        issues.push({
          code: "furniture_height_mismatch",
          message: `height drift for ${slot.slot_id}`,
          subject_id: slot.slot_id,
        });
      }
    }
  }

  if (params.camera) {
    auditCamera(params.manifest, params.camera, issues);
  }

  const expectedFurnitureSlots = new Set<string>();
  if (params.furnitureSlots != null) {
    for (const slot of params.furnitureSlots) {
      expectedFurnitureSlots.add(slot.slot_id);
    }
  }
  for (const node of params.manifest.nodes) {
    if (node.kind === "furniture_proxy") {
      expectedFurnitureSlots.add(node.semantic_id);
    }
  }

  const furnitureBindingCounts = new Map<string, number>();
  for (const binding of params.manifest.furniture_bindings) {
    furnitureBindingCounts.set(
      binding.slot_id,
      (furnitureBindingCounts.get(binding.slot_id) ?? 0) + 1,
    );
  }
  const unresolvedFurnitureSlots: string[] = [];
  for (const slotId of expectedFurnitureSlots) {
    const count = furnitureBindingCounts.get(slotId) ?? 0;
    if (count === 0) {
      unresolvedFurnitureSlots.push(slotId);
      issues.push({
        code: "furniture_binding_missing",
        message: `furniture binding missing for ${slotId}`,
        subject_id: slotId,
      });
      continue;
    }
    if (count > 1) {
      issues.push({
        code: "furniture_binding_duplicate",
        message: `furniture binding for ${slotId} appears ${count} times`,
        subject_id: slotId,
      });
    }
    const binding = params.manifest.furniture_bindings.find((item) => item.slot_id === slotId);
    if (!binding || binding.status !== "resolved") {
      unresolvedFurnitureSlots.push(slotId);
      issues.push({
        code: "furniture_binding_unresolved",
        message: `furniture binding unresolved for ${slotId}`
          + (binding?.reason_code ? ` (${binding.reason_code})` : ""),
        subject_id: slotId,
      });
    }
  }
  for (const [slotId, count] of furnitureBindingCounts) {
    if (!expectedFurnitureSlots.has(slotId)) {
      issues.push({
        code: "furniture_binding_unexpected",
        message: `furniture binding ${slotId} not in expected slots`,
        subject_id: slotId,
      });
    }
    if (count > 1 && !expectedFurnitureSlots.has(slotId)) {
      issues.push({
        code: "furniture_binding_duplicate",
        message: `furniture binding for ${slotId} appears ${count} times`,
        subject_id: slotId,
      });
    }
  }

  const EXPECTED_PBR_SLOTS = ["floor", "wall", "ceiling"] as const;
  const materialBindings = params.manifest.material_bindings ?? [];
  const pbrBindingCounts = new Map<string, number>();
  for (const binding of materialBindings) {
    pbrBindingCounts.set(binding.slot, (pbrBindingCounts.get(binding.slot) ?? 0) + 1);
  }
  const unresolvedPbrSlots: string[] = [];
  for (const slot of EXPECTED_PBR_SLOTS) {
    const count = pbrBindingCounts.get(slot) ?? 0;
    if (count === 0) {
      unresolvedPbrSlots.push(slot);
      issues.push({
        code: "pbr_binding_missing",
        message: `pbr binding missing for ${slot}`,
        subject_id: slot,
      });
      continue;
    }
    if (count > 1) {
      issues.push({
        code: "pbr_binding_duplicate",
        message: `pbr binding for ${slot} appears ${count} times`,
        subject_id: slot,
      });
    }
    const binding = materialBindings.find((item) => item.slot === slot);
    if (!binding || binding.status !== "resolved") {
      unresolvedPbrSlots.push(slot);
      issues.push({
        code: "pbr_binding_unresolved",
        message: `pbr binding unresolved for ${slot}`
          + (binding?.reason_code ? ` (${binding.reason_code})` : ""),
        subject_id: slot,
      });
    }
  }
  for (const [slot, count] of pbrBindingCounts) {
    if (!(EXPECTED_PBR_SLOTS as readonly string[]).includes(slot)) {
      issues.push({
        code: "pbr_binding_unexpected",
        message: `pbr binding ${slot} not in expected slots`,
        subject_id: slot,
      });
    }
    if (count > 1 && !(EXPECTED_PBR_SLOTS as readonly string[]).includes(slot)) {
      issues.push({
        code: "pbr_binding_duplicate",
        message: `pbr binding for ${slot} appears ${count} times`,
        subject_id: slot,
      });
    }
  }

  const compilerIssues = params.manifest.issues ?? [];
  const compilerIssueCodes = compilerIssues.map((issue) => issue.code);
  for (const issue of compilerIssues) {
    issues.push({
      code: "compiler_issue",
      message: `${issue.code}: ${issue.message}`.slice(0, 160),
      subject_id: issue.subject_id ?? undefined,
    });
  }

  const resolved = params.manifest.furniture_bindings.filter((b) => b.status === "resolved");
  const resolvedCodes = resolved
    .map((b) => b.design_asset_code)
    .filter((code): code is string => Boolean(code));
  const hardcoded = new Set(params.hardcodedModelFiles ?? []);
  const hardcodedDiff = resolvedCodes.filter((code) => !hardcoded.has(code));
  const completenessOk = unresolvedFurnitureSlots.length === 0
    && unresolvedPbrSlots.length === 0
    && !issues.some((issue) =>
      issue.code === "furniture_binding_missing"
      || issue.code === "furniture_binding_duplicate"
      || issue.code === "furniture_binding_unexpected"
      || issue.code === "pbr_binding_missing"
      || issue.code === "pbr_binding_duplicate"
      || issue.code === "pbr_binding_unexpected"
      || issue.code === "compiler_issue"
    );

  return {
    ok: issues.length === 0,
    completeness_ok: completenessOk,
    issues,
    resolved_asset_codes: resolvedCodes,
    hardcoded_diff_codes: hardcodedDiff,
    unresolved_furniture_slots: unresolvedFurnitureSlots,
    unresolved_pbr_slots: unresolvedPbrSlots,
    compiler_issue_codes: compilerIssueCodes,
  };
}

/** 脱敏审计日志：禁止 token / 完整签名 URL / prompt。 */
export function formatShadowAuditLog(result: ShadowAuditResult): string {
  const safeIssues = result.issues.map((issue) => ({
    code: issue.code,
    subject_id: issue.subject_id,
    message: issue.message.slice(0, 120),
  }));
  return JSON.stringify({
    kind: "compiled_preview_shadow_audit",
    ok: result.ok,
    completeness_ok: result.completeness_ok,
    issue_count: result.issues.length,
    issues: safeIssues,
    unresolved_furniture_slots: result.unresolved_furniture_slots,
    unresolved_pbr_slots: result.unresolved_pbr_slots,
    compiler_issue_codes: result.compiler_issue_codes,
    resolved_asset_codes: result.resolved_asset_codes,
    hardcoded_diff_codes: result.hardcoded_diff_codes,
  });
}
