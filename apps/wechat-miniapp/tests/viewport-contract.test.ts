import { describe, expect, it } from "vitest";

import {
  cameraViewportHash,
  viewportForCamera,
} from "../miniprogram/lib/floorplan/viewport-contract";
import type { CameraViewportContract } from "../miniprogram/lib/floorplan/viewport-contract";
import {
  buildSpaceCores,
  cameraSelectionHint,
} from "../miniprogram/lib/render-space/index";


function fixture(): CameraViewportContract {
  return {
    version: "camera-viewport-v2",
    hash_version: "camera-viewport-hash-v1",
    camera_preset_id: "system-best-v2:r1:layout-3",
    camera_hash: "",
    eye_mm: { x: 500.125, y: 1500, z: 3500.5 },
    target_mm: { x: 2500, y: 1200, z: 2000 },
    up: { x: 0, y: 1, z: 0 },
    fov_horizontal_deg: 60,
    near_mm: 50,
    far_mm: 50000,
    logical_viewport: { width: 1200, height: 800 },
    provider_input: { width: 1200, height: 800 },
    requested_output: { width: 1200, height: 800 },
    display_size: { width: 750, height: 500 },
    resize_policy_version: "resize-policy-v1",
    crop_policy: "none",
    structure_hash: "a".repeat(64),
    layout_revision: 3,
  };
}


describe("camera viewport contract", () => {
  it("matches the Python canonical hash vector", () => {
    expect(cameraViewportHash(fixture())).toBe(
      "6c13e60942025124bd1780ce6ad2d1cfb6dd9356633f689dfb4b5118190aaf23",
    );
  });

  it("only changes camera fields when the user adjusts the view", () => {
    const base = fixture();
    const changed = viewportForCamera(base, {
      eyeXMm: 600,
      eyeYMm: 3400,
      targetXMm: 2400,
      targetYMm: 1900,
    });

    expect(changed.camera_hash).toBe(cameraViewportHash(changed));
    expect(changed.camera_hash).not.toBe(cameraViewportHash(base));
    expect(changed.logical_viewport).toEqual(base.logical_viewport);
    expect(changed.requested_output).toEqual(base.requested_output);
    expect(changed.crop_policy).toBe("none");
    expect(changed.preview_asset_id).toBeNull();
    expect(changed.preview_content_hash).toBeNull();
  });

  it("uses the backend viewport as the only system-best preset", () => {
    const viewport = fixture();
    const spaces = buildSpaceCores({
      structure_snapshot_id: "snapshot-1",
      structure_hash: viewport.structure_hash,
      schema_version: 1,
      layout_revision: viewport.layout_revision,
      override_stale: false,
      rooms: [{
        room_id: "r1",
        room_label: "客厅",
        origin_world_x: 0,
        origin_world_y: 0,
        polygon: [[0, 0], [5000, 0], [5000, 4000], [0, 4000]],
        items: [],
        skipped: [],
        camera_viewport: viewport,
        camera_selection_reason_code: "preferred_distance_relaxed",
        camera_composition_version: "camera-composition-v1",
        camera_composition_metrics: null,
      }],
    });

    expect(spaces).toHaveLength(1);
    expect(spaces[0].viewportContract).toEqual(viewport);
    expect(spaces[0].presets).toEqual([{
      eyeXMm: viewport.eye_mm.x,
      eyeYMm: viewport.eye_mm.z,
      targetXMm: viewport.target_mm.x,
      targetYMm: viewport.target_mm.z,
    }]);
    expect(spaces[0].cameraSelectionReasonCode).toBe(
      "preferred_distance_relaxed",
    );
    expect(cameraSelectionHint(spaces[0].cameraSelectionReasonCode)).toBe(
      "空间较小 · 已采用安全广角视角",
    );
  });
});
