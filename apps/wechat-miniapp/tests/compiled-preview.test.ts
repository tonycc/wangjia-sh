import { createHash } from "node:crypto";
import { describe, expect, it } from "vitest";

import {
  auditCompiledPreview,
  formatShadowAuditLog,
  inspectGlbHeader,
  type PreviewManifest,
} from "../miniprogram/lib/gltf/compiled-preview";
import { sha256Hex } from "../miniprogram/lib/gltf/sha256";

function buildMinimalGlb(extras: Record<string, unknown>, nodeNames: string[]): ArrayBuffer {
  const gltf = {
    asset: { version: "2.0", extras },
    nodes: nodeNames.map((name) => ({ name })),
    scenes: [{ nodes: [0] }],
    scene: 0,
  };
  const json = new TextEncoder().encode(JSON.stringify(gltf));
  const pad = (4 - (json.length % 4)) % 4;
  const jsonPadded = new Uint8Array(json.length + pad);
  jsonPadded.set(json);
  for (let i = 0; i < pad; i += 1) {
    jsonPadded[json.length + i] = 0x20;
  }
  const total = 12 + 8 + jsonPadded.length;
  const out = new ArrayBuffer(total);
  const view = new DataView(out);
  view.setUint32(0, 0x46546c67, true);
  view.setUint32(4, 2, true);
  view.setUint32(8, total, true);
  view.setUint32(12, jsonPadded.length, true);
  view.setUint32(16, 0x4e4f534a, true);
  new Uint8Array(out, 20).set(jsonPadded);
  return out;
}

describe("compiled-preview shadow audit", () => {
  it("inspects glb header and json chunk", () => {
    const buffer = buildMinimalGlb({ scene_spec_content_hash: "abc" }, ["floor:r1"]);
    const result = inspectGlbHeader(buffer);
    expect(result.ok).toBe(true);
    expect(result.json?.asset).toBeTruthy();
  });

  it("matches node crypto sha256", () => {
    const buffer = buildMinimalGlb({ scene_spec_content_hash: "abc" }, ["floor:r1"]);
    const expected = createHash("sha256").update(Buffer.from(buffer)).digest("hex");
    expect(sha256Hex(buffer)).toBe(expected);
  });

  it("flags missing glb nodes and keeps log sanitized", () => {
    const hash = "d".repeat(64);
    const manifest: PreviewManifest = {
      scene_spec_content_hash: hash,
      glb_content_hash: "e".repeat(64),
      compiler_version: "scene-compiler-v3",
      nodes: [
        {
          semantic_id: "sofa-1",
          kind: "furniture_proxy",
          glb_node_name: "furniture:sofa-1",
          world_x_mm: 0,
          world_y_mm: 0,
          world_z_mm: 0,
        },
      ],
      furniture_bindings: [
        {
          slot_id: "sofa-1",
          status: "resolved",
          design_asset_code: "sofa_ready",
          preview_lod: { uri: "https://example.com/x.glb?sign=SECRET" },
        },
      ],
      camera: { eye_mm: [0, 1500, 0], target_mm: [0, 1200, 1000], fov_horizontal_deg: 60 },
    };
    const buffer = buildMinimalGlb({ scene_spec_content_hash: hash }, ["floor:r1"]);
    const result = auditCompiledPreview({
      glbBuffer: buffer,
      manifest,
      hardcodedModelFiles: ["sofa"],
    });
    expect(result.ok).toBe(false);
    expect(result.issues.some((issue) => issue.code === "missing_glb_node")).toBe(true);
    expect(result.hardcoded_diff_codes).toContain("sofa_ready");
    const log = formatShadowAuditLog(result);
    expect(log).not.toContain("SECRET");
    expect(log).not.toContain("sign=");
  });

  it("detects missing expected walls even when manifest has zero walls", () => {
    const hash = "f".repeat(64);
    const buffer = buildMinimalGlb({ scene_spec_content_hash: hash }, ["floor:r1"]);
    const glbHash = sha256Hex(buffer);
    const manifest: PreviewManifest = {
      scene_spec_content_hash: hash,
      glb_content_hash: glbHash,
      compiler_version: "scene-compiler-v4",
      nodes: [],
      furniture_bindings: [],
      camera: { eye_mm: [0, 1500, 0], target_mm: [0, 1200, 1000], fov_horizontal_deg: 60 },
    };
    const result = auditCompiledPreview({
      glbBuffer: buffer,
      manifest,
      expectedGlbContentHash: glbHash,
      walls: [
        {
          id: "wall-s-0",
          sourceId: "wall-s",
          p0: { x: 0, y: 0 },
          p1: { x: 5000, y: 0 },
          thickness: 120,
          bottom: 0,
          top: 2800,
          openings: [],
        },
      ],
    });
    expect(result.issues.some((issue) => issue.code === "wall_missing_in_manifest")).toBe(true);
  });

  it("does not double-count vertical wall bands for length audit", () => {
    const hash = "1".repeat(64);
    const buffer = buildMinimalGlb(
      { scene_spec_content_hash: hash },
      [
        "wall:wall-n:0:0",
        "wall:wall-n:0:1",
        "wall:wall-n:0:2",
        "wall:wall-n:0:3",
        "opening:window-1",
      ],
    );
    const glbHash = sha256Hex(buffer);
    // 5000mm 墙：侧段 2000 + 洞口跨度上窗台/过梁各 1500（同水平区间）+ 侧段 1500
    // 朴素累加=6500，并集后仍为 5000
    const manifest: PreviewManifest = {
      scene_spec_content_hash: hash,
      glb_content_hash: glbHash,
      compiler_version: "scene-compiler-v4",
      nodes: [
        {
          semantic_id: "wall-n",
          kind: "wall_solid",
          glb_node_name: "wall:wall-n:0:0",
          world_x_mm: 1000,
          world_y_mm: 1400,
          world_z_mm: 0,
          width_mm: 2000,
          depth_mm: 120,
          height_mm: 2800,
          extras: { segment_index: 0 },
        },
        {
          semantic_id: "wall-n",
          kind: "wall_solid",
          glb_node_name: "wall:wall-n:0:1",
          world_x_mm: 2750,
          world_y_mm: 450,
          world_z_mm: 0,
          width_mm: 1500,
          depth_mm: 120,
          height_mm: 900,
          extras: { segment_index: 0 },
        },
        {
          semantic_id: "wall-n",
          kind: "wall_solid",
          glb_node_name: "wall:wall-n:0:2",
          world_x_mm: 2750,
          world_y_mm: 2500,
          world_z_mm: 0,
          width_mm: 1500,
          depth_mm: 120,
          height_mm: 600,
          extras: { segment_index: 0 },
        },
        {
          semantic_id: "wall-n",
          kind: "wall_solid",
          glb_node_name: "wall:wall-n:0:3",
          world_x_mm: 4250,
          world_y_mm: 1400,
          world_z_mm: 0,
          width_mm: 1500,
          depth_mm: 120,
          height_mm: 2800,
          extras: { segment_index: 0 },
        },
        {
          semantic_id: "window-1",
          kind: "opening_proxy",
          glb_node_name: "opening:window-1",
          world_x_mm: 2750,
          world_y_mm: 1550,
          world_z_mm: 0,
          width_mm: 1500,
          height_mm: 1300,
          extras: { host_wall_id: "wall-n" },
        },
      ],
      furniture_bindings: [],
      camera: { eye_mm: [0, 1500, 0], target_mm: [0, 1200, 1000], fov_horizontal_deg: 60 },
    };
    const result = auditCompiledPreview({
      glbBuffer: buffer,
      manifest,
      expectedGlbContentHash: glbHash,
      walls: [
        {
          id: "wall-n-0",
          sourceId: "wall-n",
          p0: { x: 0, y: 0 },
          p1: { x: 5000, y: 0 },
          thickness: 120,
          bottom: 0,
          top: 2800,
          openings: [{ id: "window-1", t0: 2000, t1: 3500, bottom: 900, top: 2200 }],
        },
      ],
    });
    expect(result.issues.some((issue) => issue.code === "wall_length_mismatch")).toBe(false);
  });

  it("flags truncated glb chunk and missing furniture dimensions", () => {
    const truncated = new ArrayBuffer(16);
    const view = new DataView(truncated);
    view.setUint32(0, 0x46546c67, true);
    view.setUint32(4, 2, true);
    view.setUint32(8, 16, true);
    const truncatedResult = inspectGlbHeader(truncated);
    expect(truncatedResult.ok).toBe(false);
    expect(
      truncatedResult.issues.some((issue) => issue.code === "glb_truncated"
        || issue.code === "glb_length_mismatch"),
    ).toBe(true);

    const hash = "a".repeat(64);
    const buffer = buildMinimalGlb({ scene_spec_content_hash: hash }, ["furniture:sofa-1"]);
    const glbHash = sha256Hex(buffer);
    const manifest: PreviewManifest = {
      scene_spec_content_hash: hash,
      glb_content_hash: glbHash,
      compiler_version: "scene-compiler-v4",
      nodes: [
        {
          semantic_id: "sofa-1",
          kind: "furniture_proxy",
          glb_node_name: "furniture:sofa-1",
          world_x_mm: 100,
          world_y_mm: 400,
          world_z_mm: 200,
        },
      ],
      furniture_bindings: [],
      camera: { eye_mm: [0, 1500, 0], target_mm: [0, 1200, 1000], fov_horizontal_deg: 60 },
    };
    const result = auditCompiledPreview({
      glbBuffer: buffer,
      manifest,
      expectedGlbContentHash: glbHash,
      furnitureSlots: [
        {
          slot_id: "sofa-1",
          world_x_mm: 100,
          world_z_mm: 200,
          orientation_deg: 90,
          width_mm: 2200,
          depth_mm: 900,
          height_mm: 800,
        },
      ],
    });
    expect(result.issues.some((issue) => issue.code === "furniture_width_missing")).toBe(true);
    expect(result.issues.some((issue) => issue.code === "furniture_depth_missing")).toBe(true);
    expect(result.issues.some((issue) => issue.code === "furniture_height_missing")).toBe(true);
    expect(result.issues.some((issue) => issue.code === "furniture_orientation_missing")).toBe(true);
  });

  it("flags depth/height furniture drift and glb hash mismatch", () => {
    const hash = "a".repeat(64);
    const buffer = buildMinimalGlb(
      { scene_spec_content_hash: hash },
      ["furniture:sofa-1"],
    );
    const manifest: PreviewManifest = {
      scene_spec_content_hash: hash,
      glb_content_hash: "b".repeat(64),
      compiler_version: "scene-compiler-v5",
      nodes: [
        {
          semantic_id: "sofa-1",
          kind: "furniture_proxy",
          glb_node_name: "furniture:sofa-1",
          world_x_mm: 100,
          world_y_mm: 400,
          world_z_mm: 200,
          orientation_deg: 90,
          width_mm: 2200,
          depth_mm: 900,
          height_mm: 800,
        },
      ],
      furniture_bindings: [
        { slot_id: "sofa-1", status: "resolved", design_asset_code: "sofa_ready" },
      ],
      material_bindings: [
        { slot: "floor", status: "resolved", code: "floor_a" },
        { slot: "wall", status: "resolved", code: "wall_a" },
        { slot: "ceiling", status: "resolved", code: "ceil_a" },
      ],
      issues: [],
      camera: { eye_mm: [0, 1500, 0], target_mm: [0, 1200, 1000], fov_horizontal_deg: 60 },
    };
    const result = auditCompiledPreview({
      glbBuffer: buffer,
      manifest,
      expectedGlbContentHash: "c".repeat(64),
      furnitureSlots: [
        {
          slot_id: "sofa-1",
          world_x_mm: 100,
          world_z_mm: 200,
          orientation_deg: 90,
          width_mm: 2200,
          depth_mm: 500,
          height_mm: 400,
        },
      ],
    });
    expect(result.issues.some((issue) => issue.code === "glb_content_hash_mismatch")).toBe(true);
    expect(result.issues.some((issue) => issue.code === "furniture_depth_mismatch")).toBe(true);
    expect(result.issues.some((issue) => issue.code === "furniture_height_mismatch")).toBe(true);
  });

  it("flags missing furniture/pbr bindings as incomplete", () => {
    const hash = "4".repeat(64);
    const buffer = buildMinimalGlb({ scene_spec_content_hash: hash }, ["furniture:sofa-1"]);
    const glbHash = sha256Hex(buffer);
    const manifest: PreviewManifest = {
      scene_spec_content_hash: hash,
      glb_content_hash: glbHash,
      compiler_version: "scene-compiler-v6",
      nodes: [
        {
          semantic_id: "sofa-1",
          kind: "furniture_proxy",
          glb_node_name: "furniture:sofa-1",
          world_x_mm: 100,
          world_y_mm: 400,
          world_z_mm: 200,
          orientation_deg: 0,
          width_mm: 2200,
          depth_mm: 900,
          height_mm: 800,
        },
      ],
      // 故意缺少 furniture binding 与 wall/ceiling PBR binding
      furniture_bindings: [],
      material_bindings: [{ slot: "floor", status: "resolved", code: "floor_a" }],
      issues: [],
      camera: { eye_mm: [0, 1500, 0], target_mm: [0, 1200, 1000], fov_horizontal_deg: 60 },
    };
    const result = auditCompiledPreview({
      glbBuffer: buffer,
      manifest,
      expectedGlbContentHash: glbHash,
      furnitureSlots: [
        {
          slot_id: "sofa-1",
          world_x_mm: 100,
          world_z_mm: 200,
          orientation_deg: 0,
          width_mm: 2200,
          depth_mm: 900,
          height_mm: 800,
        },
      ],
    });
    expect(result.ok).toBe(false);
    expect(result.completeness_ok).toBe(false);
    expect(result.issues.some((issue) => issue.code === "furniture_binding_missing")).toBe(true);
    expect(result.issues.some((issue) => issue.code === "pbr_binding_missing"
      && issue.subject_id === "wall")).toBe(true);
    expect(result.issues.some((issue) => issue.code === "pbr_binding_missing"
      && issue.subject_id === "ceiling")).toBe(true);
  });

  it("does not treat unresolved furniture/pbr as ok", () => {
    const hash = "2".repeat(64);
    const buffer = buildMinimalGlb({ scene_spec_content_hash: hash }, ["furniture:sofa-1"]);
    const glbHash = sha256Hex(buffer);
    const manifest: PreviewManifest = {
      scene_spec_content_hash: hash,
      glb_content_hash: glbHash,
      compiler_version: "scene-compiler-v5",
      nodes: [
        {
          semantic_id: "sofa-1",
          kind: "furniture_proxy",
          glb_node_name: "furniture:sofa-1",
          world_x_mm: 100,
          world_y_mm: 400,
          world_z_mm: 200,
          orientation_deg: 0,
          width_mm: 2200,
          depth_mm: 900,
          height_mm: 800,
        },
      ],
      furniture_bindings: [
        { slot_id: "sofa-1", status: "unresolved", reason_code: "ASSET_UNRESOLVED" },
      ],
      material_bindings: [
        { slot: "floor", status: "unresolved", reason_code: "PBR_UNRESOLVED" },
        { slot: "wall", status: "unresolved", reason_code: "PBR_UNRESOLVED" },
        { slot: "ceiling", status: "unresolved", reason_code: "PBR_UNRESOLVED" },
      ],
      issues: [
        {
          code: "PBR_UNRESOLVED",
          severity: "warning",
          message: "no production-ready PBR for slot floor",
          subject_id: "floor",
        },
      ],
      camera: { eye_mm: [0, 1500, 0], target_mm: [0, 1200, 1000], fov_horizontal_deg: 60 },
    };
    const result = auditCompiledPreview({
      glbBuffer: buffer,
      manifest,
      expectedGlbContentHash: glbHash,
      furnitureSlots: [
        {
          slot_id: "sofa-1",
          world_x_mm: 100,
          world_z_mm: 200,
          orientation_deg: 0,
          width_mm: 2200,
          depth_mm: 900,
          height_mm: 800,
        },
      ],
    });
    expect(result.ok).toBe(false);
    expect(result.completeness_ok).toBe(false);
    expect(result.unresolved_furniture_slots).toEqual(["sofa-1"]);
    expect(result.unresolved_pbr_slots).toEqual(["floor", "wall", "ceiling"]);
    expect(result.issues.some((issue) => issue.code === "furniture_binding_unresolved")).toBe(true);
    expect(result.issues.some((issue) => issue.code === "pbr_binding_unresolved")).toBe(true);
    expect(result.issues.some((issue) => issue.code === "compiler_issue")).toBe(true);
    const log = formatShadowAuditLog(result);
    expect(log).toContain('"ok":false');
    expect(log).toContain('"completeness_ok":false');
    expect(log).toContain("sofa-1");
  });

  it("flags unexpected furniture and opening height/host gaps", () => {
    const hash = "3".repeat(64);
    const buffer = buildMinimalGlb(
      { scene_spec_content_hash: hash },
      ["furniture:extra-1", "opening:window-1"],
    );
    const glbHash = sha256Hex(buffer);
    const manifest: PreviewManifest = {
      scene_spec_content_hash: hash,
      glb_content_hash: glbHash,
      compiler_version: "scene-compiler-v5",
      nodes: [
        {
          semantic_id: "extra-1",
          kind: "furniture_proxy",
          glb_node_name: "furniture:extra-1",
          world_x_mm: 10,
          world_y_mm: 400,
          world_z_mm: 20,
          orientation_deg: 0,
          width_mm: 1000,
          depth_mm: 500,
          height_mm: 800,
        },
        {
          semantic_id: "window-1",
          kind: "opening_proxy",
          glb_node_name: "opening:window-1",
          world_x_mm: 2750,
          world_y_mm: 1550,
          world_z_mm: 0,
          // width/height/host intentionally omitted or wrong height
        },
      ],
      furniture_bindings: [],
      material_bindings: [],
      issues: [],
      camera: { eye_mm: [0, 1500, 0], target_mm: [0, 1200, 1000], fov_horizontal_deg: 60 },
    };
    const result = auditCompiledPreview({
      glbBuffer: buffer,
      manifest,
      expectedGlbContentHash: glbHash,
      furnitureSlots: [],
      walls: [
        {
          id: "wall-n-0",
          sourceId: "wall-n",
          p0: { x: 0, y: 0 },
          p1: { x: 5000, y: 0 },
          thickness: 120,
          bottom: 0,
          top: 2800,
          openings: [{ id: "window-1", t0: 2000, t1: 3500, bottom: 900, top: 2200 }],
        },
      ],
    });
    expect(result.issues.some((issue) => issue.code === "furniture_unexpected_in_manifest")).toBe(
      true,
    );
    expect(result.issues.some((issue) => issue.code === "opening_host_missing")).toBe(true);
    expect(result.issues.some((issue) => issue.code === "opening_width_missing")).toBe(true);
    expect(result.issues.some((issue) => issue.code === "opening_height_missing")).toBe(true);

    const heightDriftManifest: PreviewManifest = {
      ...manifest,
      nodes: [
        {
          semantic_id: "window-1",
          kind: "opening_proxy",
          glb_node_name: "opening:window-1",
          world_x_mm: 2750,
          world_y_mm: 1550,
          world_z_mm: 0,
          width_mm: 1500,
          height_mm: 400,
          extras: { host_wall_id: "wall-n" },
        },
      ],
    };
    const heightResult = auditCompiledPreview({
      glbBuffer: buffer,
      manifest: heightDriftManifest,
      expectedGlbContentHash: glbHash,
      furnitureSlots: [],
      walls: [
        {
          id: "wall-n-0",
          sourceId: "wall-n",
          p0: { x: 0, y: 0 },
          p1: { x: 5000, y: 0 },
          thickness: 120,
          bottom: 0,
          top: 2800,
          openings: [{ id: "window-1", t0: 2000, t1: 3500, bottom: 900, top: 2200 }],
        },
      ],
    });
    expect(heightResult.issues.some((issue) => issue.code === "opening_height_mismatch")).toBe(
      true,
    );
  });

  it("tolerates known ~100mm SceneSpec vs structure-snapshot opening height drift", () => {
    const hash = "5".repeat(64);
    const buffer = buildMinimalGlb(
      { scene_spec_content_hash: hash },
      ["opening:window-1", "wall:wall-n:0:0"],
    );
    const glbHash = sha256Hex(buffer);
    const manifest: PreviewManifest = {
      scene_spec_content_hash: hash,
      glb_content_hash: glbHash,
      compiler_version: "scene-compiler-v6",
      nodes: [
        {
          semantic_id: "wall-n",
          kind: "wall_solid",
          glb_node_name: "wall:wall-n:0:0",
          world_x_mm: 2500,
          world_y_mm: 1400,
          world_z_mm: 0,
          width_mm: 5000,
          depth_mm: 120,
          height_mm: 2800,
        },
        {
          semantic_id: "window-1",
          kind: "opening_proxy",
          glb_node_name: "opening:window-1",
          // SceneSpec: sill 900 head 2200 → h=1300, midY=1550
          world_x_mm: 2750,
          world_y_mm: 1550,
          world_z_mm: 0,
          width_mm: 1500,
          height_mm: 1300,
          extras: { host_wall_id: "wall-n" },
        },
      ],
      furniture_bindings: [],
      material_bindings: [
        { slot: "floor", status: "resolved", code: "f" },
        { slot: "wall", status: "resolved", code: "w" },
        { slot: "ceiling", status: "resolved", code: "c" },
      ],
      issues: [],
      camera: { eye_mm: [0, 1500, 0], target_mm: [0, 1200, 1000], fov_horizontal_deg: 60 },
    };
    const result = auditCompiledPreview({
      glbBuffer: buffer,
      manifest,
      expectedGlbContentHash: glbHash,
      furnitureSlots: [],
      walls: [
        {
          id: "wall-n-0",
          sourceId: "wall-n",
          p0: { x: 0, y: 0 },
          p1: { x: 5000, y: 0 },
          thickness: 120,
          bottom: 0,
          top: 2800,
          // structure curve3d: 900–2100 → h=1200
          openings: [{ id: "window-1", t0: 2000, t1: 3500, bottom: 900, top: 2100 }],
        },
      ],
    });
    expect(result.issues.some((issue) => issue.code === "opening_height_mismatch")).toBe(false);
  });
});
