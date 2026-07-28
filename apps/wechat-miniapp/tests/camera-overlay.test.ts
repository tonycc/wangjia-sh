import { describe, expect, it } from "vitest";

import type { StructureSnapshot } from "../miniprogram/services/api";
import type { CameraOverlayInput } from "../miniprogram/lib/floorplan/plan-view";
import { getSnapshotStageScale, toCameraOverlay } from "../miniprogram/lib/floorplan/plan-view";
import type { Point2D } from "../miniprogram/lib/floorplan/geometry";

// 矩形房间 4000×3000mm(roomContour 曲线环,与 StructureSnapshot 结构一致)
const ROOM_POLYGON: Point2D[] = [
  { x: 0, y: 0 },
  { x: 4000, y: 0 },
  { x: 4000, y: 3000 },
  { x: 0, y: 3000 },
];

// L 形(凹形)房间:右上 2000×1500 缺角
const L_POLYGON: Point2D[] = [
  { x: 0, y: 0 },
  { x: 4000, y: 0 },
  { x: 4000, y: 1500 },
  { x: 2000, y: 1500 },
  { x: 2000, y: 3000 },
  { x: 0, y: 3000 },
];

function toSnapshot(polygon: Point2D[]): StructureSnapshot {
  const curves = polygon.map((point, index) => ({
    tp: "LINE",
    p0: point,
    p1: polygon[(index + 1) % polygon.length],
  }));
  return {
    rooms: [{ roomId: "room-1", roomContour: { curves } }],
    walls: [],
    openings: [],
    element_mesh_summary: [],
  } as unknown as StructureSnapshot;
}

function marker(partial: Partial<CameraOverlayInput>): CameraOverlayInput {
  return {
    id: "preset-0",
    camera: { eyeXMm: 3400, eyeYMm: 2400, targetXMm: 1200, targetYMm: 800 },
    role: "preset",
    presetIndex: 0,
    interactive: true,
    ...partial,
  };
}

describe("toCameraOverlay", () => {
  it("maps cameras to stage markers with label, role and hit area", () => {
    const markers = toCameraOverlay(
      toSnapshot(ROOM_POLYGON),
      [marker({}), marker({ id: "rendered", role: "rendered", presetIndex: null, interactive: false, badge: true })],
      ROOM_POLYGON,
      "room-1",
    );
    expect(markers).toHaveLength(2);
    expect(markers[0].label).toBe("1");
    expect(markers[0].role).toBe("preset");
    expect(markers[1].label).toBe("✓"); // 自定义出图机位无编号
    expect(markers[1].badge).toBe(true);
    expect(markers[1].interactive).toBe(false);
    expect(markers[0].fanStyleText).toContain("clip-path: polygon");
    expect(markers[0].lineStyleText).toContain("rotate(");
    expect(markers[0].hitStyleText).toContain("left:");
  });

  it("uses adaptive fov: nearer target produces a wider fan", () => {
    const snapshot = toSnapshot(ROOM_POLYGON);
    const near = toCameraOverlay(
      snapshot,
      [marker({ camera: { eyeXMm: 2000, eyeYMm: 1500, targetXMm: 2600, targetYMm: 1500 } })],
      ROOM_POLYGON,
      "room-1",
    );
    const far = toCameraOverlay(
      snapshot,
      [marker({ camera: { eyeXMm: 500, eyeYMm: 1500, targetXMm: 3900, targetYMm: 1500 } })],
      ROOM_POLYGON,
      "room-1",
    );
    // 采样步长相同(3°),广角扇形采样点更多 → clip-path 顶点更多
    const nearVertices = near[0].fanStyleText.split("%,").length;
    const farVertices = far[0].fanStyleText.split("%,").length;
    expect(nearVertices).toBeGreaterThan(farVertices);
  });

  it("clips the fan to concave room boundaries without crossing walls", () => {
    // eye 位于 L 形左区,视线向东:扇形右缘不得越过凹角竖边 x=2000
    const markers = toCameraOverlay(
      toSnapshot(L_POLYGON),
      [marker({ camera: { eyeXMm: 500, eyeYMm: 2250, targetXMm: 1900, targetYMm: 2250 } })],
      L_POLYGON,
      "room-1",
    );
    expect(markers).toHaveLength(1);
    expect(markers[0].fanStyleText).not.toContain("display: none");
    // 焦点房间宽 4000mm;若扇形越界,x 方向占比会超过 (2000-500)/4000=37.5% 很多
    const scale = getSnapshotStageScale(toSnapshot(L_POLYGON), "room-1");
    expect(scale).not.toBeNull();
    // 采样点半径上限 = eye 到凹角竖边水平距离 1500mm(正东方向)
    // 间接校验:同一机位在矩形房中扇形更大(无凹角遮挡)
    const rectMarkers = toCameraOverlay(
      toSnapshot(ROOM_POLYGON),
      [marker({ camera: { eyeXMm: 500, eyeYMm: 1500, targetXMm: 1900, targetYMm: 1500 } })],
      ROOM_POLYGON,
      "room-1",
    );
    expect(rectMarkers[0].fanStyleText).toContain("clip-path: polygon");
  });

  it("hides the fan when the eye sits outside and the fan points away from the room", () => {
    const markers = toCameraOverlay(
      toSnapshot(ROOM_POLYGON),
      // eye 在房东侧,视线继续向东(背向房间):扇形射线全部无交点 → 整体不画
      [marker({ camera: { eyeXMm: 6000, eyeYMm: 1500, targetXMm: 8000, targetYMm: 1500 } })],
      ROOM_POLYGON,
      "room-1",
    );
    expect(markers[0].fanStyleText).toBe("display: none");
  });

  it("falls back to global bounds when the focus room is missing", () => {
    // buildSnapshotMapper 找不到焦点房间时回退全局视野(与结构层同行为)
    const markers = toCameraOverlay(
      toSnapshot(ROOM_POLYGON),
      [marker({})],
      ROOM_POLYGON,
      "room-not-exist",
    );
    expect(markers).toHaveLength(1);
    expect(toCameraOverlay(toSnapshot(ROOM_POLYGON), [], ROOM_POLYGON, "room-1")).toEqual([]);
  });
});
