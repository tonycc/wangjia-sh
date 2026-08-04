// 3D用户选视角页的纯函数与常量：相机指纹、空间列表、相机持久化和确认弹窗。
import type {
  CameraObstacle,
  UserCamera,
} from "../floorplan/camera-navigation";
import {
  clampUserCameraFov,
  isUserCameraSafe,
  MAX_USER_CAMERA_FOV_HORIZONTAL_DEG,
  MIN_USER_CAMERA_FOV_HORIZONTAL_DEG,
  roomNavigationStartCamera,
} from "../floorplan/camera-navigation";
import type { Point2D } from "../floorplan/geometry";
import { pointInPolygon } from "../floorplan/geometry";
import {
  getNumber,
  getRecordList,
  getString,
  toInterval,
  toStructureElementPoints,
} from "../floorplan/parse";
import { getSelectedSceneAsset } from "../../models/render";
import type {
  getRenderJob,
  getStructureLayout,
  getStructureSnapshot,
} from "../../services/api";

export const MIN_ROOM_AREA_SQM = 2; // 碎片房间(<2㎡)不进可渲染列表
// 缓存 scope 同时绑定结构快照/hash/布局版本；家具移动或结构更新后不复用旧相机。
export const CAMERA_STORAGE_PREFIX = "render-space-cameras:v11:";
// 与后端覆盖机位校验同口径:eye/target 均在房内且间距 ≥300mm
export const MIN_CAMERA_SEPARATION_MM = 300;

export function withTimeout<T>(
  promise: Promise<T>,
  timeoutMs: number,
  message: string,
): Promise<T> {
  return new Promise<T>((resolve, reject) => {
    const timer = setTimeout(() => reject(new Error(message)), timeoutMs);
    promise.then(
      (value) => {
        clearTimeout(timer);
        resolve(value);
      },
      (error) => {
        clearTimeout(timer);
        reject(error);
      },
    );
  });
}

export type SpaceState = "idle" | "rendering" | "done" | "failed";

export type RenderedCameraKind = "custom";

// 结果可展示条件(纯派生):done + 有图 + 当前用户相机指纹=出图相机指纹。
// 与用户的 3D/效果图切换状态共同决定 showResult，指纹相等不自动覆盖视图操作。
export function isResultEligible(
  space: {
    state: SpaceState;
    imageUrl: string;
    renderedCameraKind: RenderedCameraKind;
    renderedCamera: UserCamera | null;
  },
  selectedCamera: UserCamera | null | undefined,
): boolean {
  if (space.state !== "done" || !space.imageUrl) {
    return false;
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

// 房内家具平面位置(世界坐标)，只用于移动安全校验。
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

export interface SpaceCore {
  roomId: string;
  label: string;
  areaText: string;
  initialCamera: UserCamera | null;
  furniturePoints: SpaceFurniturePoint[];
  cameraObstacles: CameraObstacle[];
  worldPolygon: Point2D[]; // 世界坐标多边形(mm):机位合法性校验与扇形裁剪用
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
export function cameraKeyOf(camera: UserCamera | null | undefined): string {
  if (!camera) {
    return "";
  }
  return [
    Math.round(camera.eyeXMm),
    Math.round(camera.eyeYMm),
    Math.round(camera.targetXMm),
    Math.round(camera.targetYMm),
    Math.round(camera.fovHorizontalDeg * 10),
  ].join(":");
}

export function selectedCameraForSpace(
  space: Pick<SpaceCore, "initialCamera" | "roomId">,
  cameraByRoom: Record<string, UserCamera>,
): UserCamera | null {
  return cameraByRoom[space.roomId] ?? space.initialCamera;
}

export function isSpaceCameraSafe(
  space: SpaceCore,
  camera: UserCamera | null | undefined,
): camera is UserCamera {
  return Boolean(
    camera
    && isUserCameraSafe(
      camera,
      space.worldPolygon,
      space.furniturePoints,
      space.cameraObstacles,
      MIN_CAMERA_SEPARATION_MM,
    ),
  );
}

export function cameraFromSceneParams(cameraParams: unknown): UserCamera | null {
  const params = cameraParams as
    | {
      eye?: [unknown, unknown];
      fov_horizontal_deg?: unknown;
      target?: [unknown, unknown];
    }
    | undefined;
  if (!params?.eye || !params?.target) {
    return null;
  }
  const eyeXMm = getNumber(params.eye[0]);
  const eyeYMm = getNumber(params.eye[1]);
  const targetXMm = getNumber(params.target[0]);
  const targetYMm = getNumber(params.target[1]);
  if (
    eyeXMm === null
    || eyeYMm === null
    || targetXMm === null
    || targetYMm === null
  ) {
    return null;
  }
  const restoredFov = getNumber(params.fov_horizontal_deg);
  if (
    restoredFov === null
    || restoredFov < MIN_USER_CAMERA_FOV_HORIZONTAL_DEG
    || restoredFov > MAX_USER_CAMERA_FOV_HORIZONTAL_DEG
  ) {
    return null;
  }
  return {
    eyeXMm,
    eyeYMm,
    fovHorizontalDeg: clampUserCameraFov(restoredFov),
    targetXMm,
    targetYMm,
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
  const spaces: SpaceCore[] = [];
  for (const room of layout.rooms ?? []) {
    const localPolygon = (room.polygon ?? []) as number[][];
    const area = polygonAreaSqm(localPolygon);
    if (area < MIN_ROOM_AREA_SQM) {
      continue; // 碎片房间不列
    }
    // 用户相机与后端 RoomCameraOverride 使用同一世界毫米坐标系。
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
    spaces.push({
      roomId: room.room_id,
      label: room.room_label,
      areaText: `${area.toFixed(1)}㎡`,
      initialCamera: roomNavigationStartCamera(
        worldPolygon,
        furniturePoints,
        cameraObstacles,
      ),
      furniturePoints,
      cameraObstacles,
      worldPolygon,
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
): Record<string, UserCamera> {
  let raw: unknown;
  try {
    raw = wx.getStorageSync(CAMERA_STORAGE_PREFIX + cacheScope);
  } catch {
    return {};
  }
  if (!raw || typeof raw !== "object") {
    return {};
  }
  const byRoom = raw as Record<string, UserCamera>;
  const result: Record<string, UserCamera> = {};
  for (const space of spaces) {
    const camera = byRoom[space.roomId];
    if (!camera) {
      continue;
    }
    if (
      isUserCameraSafe(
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
  cameraByRoom: Record<string, UserCamera>,
): void {
  try {
    wx.setStorageSync(CAMERA_STORAGE_PREFIX + cacheScope, cameraByRoom);
  } catch {
    // 存储失败不影响当前会话
  }
}
