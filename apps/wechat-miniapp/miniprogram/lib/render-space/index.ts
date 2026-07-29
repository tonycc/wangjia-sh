// 效果图页双轨共享工具:3D 版(render-space)与 2D 平面版(render-space-plan)共用的
// 纯函数与常量——机位指纹、空间列表构建、机位持久化、配额确认弹窗等。
// 渲染编排逻辑(renderSpace/轮询/恢复)与页面 setData 耦合,双轨期仍由各页面持有。
import type {
  CameraObstacle,
  CameraPreset,
} from "../floorplan/camera-presets";
import {
  filterRoomDoorMidpoints,
  isCameraPresetSafe,
  roomCameraPresets,
} from "../floorplan/camera-presets";
import type { Point2D } from "../floorplan/geometry";
import { pointInPolygon } from "../floorplan/geometry";
import {
  getRecordList,
  getString,
  toOpeningKind,
  toOpeningPoints,
  toInterval,
  toStructureElementPoints,
} from "../floorplan/parse";
import { getSelectedSceneAsset } from "../../models/render";
import type { CameraViewportContract } from "../floorplan/viewport-contract";
import { cameraFromViewport } from "../floorplan/viewport-contract";
import type {
  getRenderJob,
  getStructureLayout,
  getStructureSnapshot,
} from "../../services/api";

export const MIN_ROOM_AREA_SQM = 2; // 碎片房间(<2㎡)不进可渲染列表
// 缓存 scope 同时绑定结构快照/hash/布局版本；家具移动或结构更新后不复用旧机位。
export const CAMERA_STORAGE_PREFIX = "render-space-cameras:v7:";
// 与后端覆盖机位校验同口径:eye/target 均在房内且间距 ≥300mm
export const MIN_CAMERA_SEPARATION_MM = 300;

export type SpaceState = "idle" | "rendering" | "done" | "failed";

// 出图机位身份:preset=预设机位出图;custom=微调机位出图;default=无预设空间走后端默认机位
export type RenderedCameraKind = "preset" | "custom" | "default";

// 结果可展示条件(纯派生):done + 有图 + (默认构图直通 | 当前选中机位指纹=出图机位指纹)。
// 与 viewMode(用户操作控制)共同决定 showResult,指纹相等不自动覆盖视图操作
export function isResultEligible(
  space: {
    state: SpaceState;
    imageUrl: string;
    renderedCameraKind: RenderedCameraKind;
    renderedCamera: CameraPreset | null;
  },
  selectedCamera: CameraPreset | null | undefined,
): boolean {
  if (space.state !== "done" || !space.imageUrl) {
    return false;
  }
  if (space.renderedCameraKind === "default") {
    return true;
  }
  const renderedKey = cameraKeyOf(space.renderedCamera);
  return renderedKey !== "" && renderedKey === cameraKeyOf(selectedCamera);
}

// 灰度埋点:wx.reportEvent 需先在微信后台配置事件 ID;低版本基础库/未配置时静默跳过
export function trackRenderSpaceEvent(
  eventName: string,
  data: Record<string, string | number>,
): void {
  try {
    const wxWithReport = wx as unknown as {
      reportEvent?: (name: string, data: Record<string, string | number>) => void;
    };
    if (typeof wxWithReport.reportEvent === "function") {
      wxWithReport.reportEvent(eventName, data);
    }
  } catch {
    // 不上报不阻断主流程
  }
}

export type RenderJobResult = Awaited<ReturnType<typeof getRenderJob>>;
export type StructureLayoutResult = Awaited<ReturnType<typeof getStructureLayout>>;
export type StructureSnapshotResult = Awaited<ReturnType<typeof getStructureSnapshot>>;
export type RenderSceneResult = NonNullable<RenderJobResult["scenes"]>[number];

// 房内家具平面位置(世界坐标)+ 占地面积 + 名称/朝向 → 机位按语义主角与朝向评分
export interface SpaceFurniturePoint {
  areaMm2: number;
  depthMm: number;
  heightMm: number;
  xMm: number;
  yMm: number;
  name?: string;
  frontDeg?: number;
  widthMm: number;
}

// 双轨页面共用的空间核心数据;各页面 SpaceItem 在此基础上扩展视图字段
export interface SpaceCore {
  roomId: string;
  label: string;
  areaText: string;
  presets: CameraPreset[];
  furniturePoints: SpaceFurniturePoint[];
  cameraObstacles: CameraObstacle[];
  worldPolygon: Point2D[]; // 世界坐标多边形(mm):机位合法性校验与扇形裁剪用
  viewportContract: CameraViewportContract | null;
  cameraSelectionReasonCode: string | null;
}

export function cameraSelectionHint(reasonCode: string | null | undefined): string {
  const messages: Record<string, string> = {
    optimal: "家具完整优先 · 空间整体最佳",
    preferred_distance_relaxed: "空间较小 · 已采用安全广角视角",
    furniture_clearance_relaxed: "家具较密 · 已采用安全净空视角",
    hero_framing_relaxed: "优选构图受限 · 已采用安全视角",
    user_override: "自定义安全视角",
    no_safe_camera: "暂无安全视角，请先调整家具布局",
  };
  return messages[reasonCode ?? ""] ?? "系统最佳视角";
}

// 房间局部多边形(mm)→ 面积(㎡),shoelace
export function polygonAreaSqm(polygon: number[][]): number {
  let area = 0;
  const n = polygon.length;
  for (let i = 0; i < n; i += 1) {
    const a = polygon[i];
    const b = polygon[(i + 1) % n];
    area += a[0] * b[1] - b[0] * a[1];
  }
  return Math.abs(area) / 2 / 1e6;
}

// 机位指纹:结果身份判断用(同一机位微调后索引不变但指纹改变)
export function cameraKeyOf(camera: CameraPreset | null | undefined): string {
  if (!camera) {
    return "";
  }
  return [
    Math.round(camera.eyeXMm),
    Math.round(camera.eyeYMm),
    Math.round(camera.targetXMm),
    Math.round(camera.targetYMm),
  ].join(":");
}

export function selectedCameraForSpace(
  space: Pick<SpaceCore, "roomId" | "presets"> & { presetIndex?: number },
  cameraByRoom: Record<string, CameraPreset>,
): CameraPreset | null {
  return (
    cameraByRoom[space.roomId]
    ?? space.presets[Math.max(0, space.presetIndex ?? 0)]
    ?? null
  );
}

export function isSpaceCameraSafe(
  space: SpaceCore,
  camera: CameraPreset | null | undefined,
): camera is CameraPreset {
  return Boolean(
    camera
    && isCameraPresetSafe(
      camera,
      space.worldPolygon,
      space.furniturePoints,
      space.cameraObstacles,
      MIN_CAMERA_SEPARATION_MM,
    ),
  );
}

export function cameraFromSceneParams(cameraParams: unknown): CameraPreset | null {
  const params = cameraParams as
    | { eye?: [number, number]; target?: [number, number] }
    | undefined;
  if (!params?.eye || !params?.target) {
    return null;
  }
  return {
    eyeXMm: params.eye[0],
    eyeYMm: params.eye[1],
    targetXMm: params.target[0],
    targetYMm: params.target[1],
  };
}

export function sceneImageUrl(scene: RenderSceneResult | undefined): string {
  const asset = getSelectedSceneAsset(scene);
  return asset?.image_url?.startsWith("http") ? asset.image_url : "";
}

export function waitMs(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

export function downloadImageToTemp(url: string): Promise<string> {
  return new Promise((resolve, reject) => {
    wx.downloadFile({
      url,
      success: (res) => {
        if (res.statusCode >= 200 && res.statusCode < 300 && res.tempFilePath) {
          resolve(res.tempFilePath);
          return;
        }
        reject(new Error(`download status ${res.statusCode}`));
      },
      fail: reject,
    });
  });
}

export function showRenderChargeConfirm(content: string): Promise<boolean> {
  return new Promise((resolve) => {
    wx.showModal({
      cancelText: "再看看",
      confirmColor: "#E8663A",
      confirmText: "确认渲染",
      content,
      fail: () => resolve(false),
      success: (result) => resolve(result.confirm),
      title: "消耗 1 次空间渲染额度",
    });
  });
}

// 布局 → 可渲染空间核心列表(面积过滤 + 世界多边形 + 家具点 + 机位预设)
export function cameraStorageScope(
  planId: string,
  layout: StructureLayoutResult,
): string {
  return [
    planId,
    layout.structure_snapshot_id,
    layout.structure_hash,
    layout.layout_revision,
  ].join(":");
}

function cameraObstaclesFromSnapshot(
  structure: StructureSnapshotResult,
): CameraObstacle[] {
  return getRecordList(structure.element_mesh_summary)
    .map((element): CameraObstacle | null => {
      const points = toStructureElementPoints(element);
      if (points.length < 3) {
        return null;
      }
      const interval = toInterval(element);
      const kind =
        getString(element.type)
        || getString(element.elementType)
        || getString(element.tp);
      const fallbackTop = /beam/i.test(kind)
        ? 0
        : /floorHole/i.test(kind)
          ? 1
          : 2800;
      return {
        bottomMm: interval.bottom,
        points,
        topMm: interval.top > interval.bottom ? interval.top : fallbackTop,
      };
    })
    .filter((obstacle): obstacle is CameraObstacle => obstacle !== null);
}

function windowOpeningPointSets(
  structure: StructureSnapshotResult,
): Point2D[][] {
  return getRecordList(structure.openings)
    .filter((opening) => {
      return toOpeningKind(opening) === "window";
    })
    .map((opening) => toOpeningPoints(opening))
    .filter((points) => points.length >= 2);
}

function obstacleBelongsToRoom(obstacle: CameraObstacle, roomPolygon: Point2D[]): boolean {
  const center = {
    x: obstacle.points.reduce((sum, point) => sum + point.x, 0) / obstacle.points.length,
    y: obstacle.points.reduce((sum, point) => sum + point.y, 0) / obstacle.points.length,
  };
  return (
    pointInPolygon(center, roomPolygon)
    || obstacle.points.some((point) => pointInPolygon(point, roomPolygon))
    || roomPolygon.some((point) => pointInPolygon(point, obstacle.points))
  );
}

export function buildSpaceCores(
  layout: StructureLayoutResult,
  structure?: StructureSnapshotResult,
): SpaceCore[] {
  const allObstacles = structure ? cameraObstaclesFromSnapshot(structure) : [];
  const allWindowPointSets = structure ? windowOpeningPointSets(structure) : [];
  const spaces: SpaceCore[] = [];
  for (const room of layout.rooms ?? []) {
    const localPolygon = (room.polygon ?? []) as number[][];
    const area = polygonAreaSqm(localPolygon);
    if (area < MIN_ROOM_AREA_SQM) {
      continue; // 碎片房间不列
    }
    // 机位预设在世界坐标多边形上计算(与后端 RoomCameraOverride 同坐标系)
    const worldPolygon = localPolygon.map((point) => ({
      x: room.origin_world_x + point[0],
      y: room.origin_world_y + point[1],
    }));
    const furniturePoints: SpaceFurniturePoint[] = (room.items ?? []).map((item) => ({
      areaMm2: item.width_mm * item.depth_mm,
      depthMm: item.depth_mm,
      heightMm: item.height_mm,
      xMm: room.origin_world_x + item.x_mm,
      yMm: room.origin_world_y + item.y_mm,
      name: item.name as string | undefined,
      frontDeg: item.orientation_deg as number | undefined,
      widthMm: item.width_mm,
    }));
    const cameraObstacles = allObstacles.filter((obstacle) =>
      obstacleBelongsToRoom(obstacle, worldPolygon),
    );
    // filterRoomDoorMidpoints 的实现是通用“开口点集贴房间边界”判定；这里复用同一
    // 几何口径筛选本房间窗中点。窗墙只作卧室机位的次级加分，不改变家具优先注视点。
    const windowMidpoints = filterRoomDoorMidpoints(
      allWindowPointSets,
      worldPolygon,
    );
    const viewportContract = (
      room.camera_viewport as CameraViewportContract | null | undefined
    ) ?? null;
    const backendCamera = cameraFromViewport(viewportContract);
    spaces.push({
      roomId: room.room_id,
      label: room.room_label,
      areaText: `${area.toFixed(1)}㎡`,
      presets: backendCamera
        ? [backendCamera]
        : roomCameraPresets(
          worldPolygon,
          furniturePoints,
          room.room_label,
          cameraObstacles,
          windowMidpoints,
        ),
      furniturePoints,
      cameraObstacles,
      worldPolygon,
      viewportContract,
      cameraSelectionReasonCode: room.camera_selection_reason_code ?? null,
    });
  }
  return spaces;
}

// 机位持久化:按 plan 存 wx.Storage;读取时按后端口径校验(eye/target 在房内、
// 间距 ≥300mm、视线不出房),结构变更产生的陈旧机位弃用回预设
export function readStoredCameras(
  cacheScope: string,
  spaces: Array<{
    cameraObstacles: CameraObstacle[];
    furniturePoints: SpaceFurniturePoint[];
    roomId: string;
    worldPolygon: Point2D[];
  }>,
): Record<string, CameraPreset> {
  let raw: unknown;
  try {
    raw = wx.getStorageSync(CAMERA_STORAGE_PREFIX + cacheScope);
  } catch {
    return {};
  }
  if (!raw || typeof raw !== "object") {
    return {};
  }
  const byRoom = raw as Record<string, CameraPreset>;
  const result: Record<string, CameraPreset> = {};
  for (const space of spaces) {
    const camera = byRoom[space.roomId];
    if (!camera) {
      continue;
    }
    if (
      isCameraPresetSafe(
        camera,
        space.worldPolygon,
        space.furniturePoints,
        space.cameraObstacles,
        MIN_CAMERA_SEPARATION_MM,
      )
    ) {
      result[space.roomId] = camera;
    }
  }
  return result;
}

export function writeStoredCameras(
  cacheScope: string,
  cameraByRoom: Record<string, CameraPreset>,
): void {
  try {
    wx.setStorageSync(CAMERA_STORAGE_PREFIX + cacheScope, cameraByRoom);
  } catch {
    // 存储失败不影响当前会话
  }
}
