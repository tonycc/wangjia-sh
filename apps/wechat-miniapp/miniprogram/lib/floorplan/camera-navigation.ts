// 用户选视角的最小几何工具。
//
// 系统只负责给3D浏览器找到一个可进入房间的导航起点，不生成多机位。卫生间起点
// 会优先保证主要卫浴设施同时可见；用户移动和旋转后的当前相机才会提交后端。
import type { Point2D } from "./geometry";
import { pointInPolygon } from "./geometry";

export type UserCamera = {
  eyeXMm: number;
  eyeYMm: number;
  fovHorizontalDeg: number;
  targetXMm: number;
  targetYMm: number;
};

export type FurniturePoint = {
  areaMm2: number;
  depthMm?: number;
  heightMm?: number;
  xMm: number;
  yMm: number;
  frontDeg?: number;
  name?: string;
  widthMm?: number;
};

export type CameraObstacle = {
  bottomMm: number;
  points: Point2D[];
  topMm: number;
};

export type BathroomFixtureKind = "basin" | "shower" | "toilet";

export type OverviewCamera = {
  eyeXMm: number;
  eyeYMm: number;
  eyeHeightMm: number;
  targetXMm: number;
  targetYMm: number;
  targetHeightMm: number;
  fovDeg: number;
};

const CAMERA_EYE_HEIGHT_MM = 1600;
const CAMERA_TARGET_HEIGHT_MM = 1000;
export const DEFAULT_USER_CAMERA_FOV_HORIZONTAL_DEG = 65;
export const MIN_USER_CAMERA_FOV_HORIZONTAL_DEG = 50;
export const MAX_USER_CAMERA_FOV_HORIZONTAL_DEG = 74;
const MIN_FURNITURE_CLEARANCE_MM = 180;
const SIGHTLINE_SAMPLE_STEP_MM = 50;
const SIGHTLINE_OBSTACLE_CLEARANCE_MM = 120;

export function clampUserCameraFov(horizontalDeg: number): number {
  const finiteValue = Number.isFinite(horizontalDeg)
    ? horizontalDeg
    : DEFAULT_USER_CAMERA_FOV_HORIZONTAL_DEG;
  const clamped = Math.max(
    MIN_USER_CAMERA_FOV_HORIZONTAL_DEG,
    Math.min(MAX_USER_CAMERA_FOV_HORIZONTAL_DEG, finiteValue),
  );
  return Math.round(clamped * 10) / 10;
}

// 捏合比例按光学视场换算，不缩放 Canvas、也不推拉相机位置。
export function opticalScaleForHorizontalFov(horizontalDeg: number): number {
  const fov = clampUserCameraFov(horizontalDeg);
  const defaultHalfFovRad =
    (DEFAULT_USER_CAMERA_FOV_HORIZONTAL_DEG * Math.PI) / 360;
  const halfFovRad = (fov * Math.PI) / 360;
  return Math.tan(defaultHalfFovRad) / Math.tan(halfFovRad);
}

export function horizontalFovForOpticalScale(scale: number): number {
  const safeScale = Number.isFinite(scale) && scale > 0 ? scale : 1;
  const defaultHalfFovRad =
    (DEFAULT_USER_CAMERA_FOV_HORIZONTAL_DEG * Math.PI) / 360;
  const horizontalDeg =
    (2 * Math.atan(Math.tan(defaultHalfFovRad) / safeScale) * 180) / Math.PI;
  return clampUserCameraFov(horizontalDeg);
}

/**
 * 保持眼位、视线长度不变，把视线绕眼位水平旋转。浏览器可连续转满 360°；
 * 旋转后的方向是否允许提交渲染，仍由 isUserCameraSafe 独立判断。
 */
export function cameraAtRelativeYaw(
  camera: UserCamera,
  yawDeg: number,
): UserCamera {
  const deltaX = camera.targetXMm - camera.eyeXMm;
  const deltaY = camera.targetYMm - camera.eyeYMm;
  const baseDistance = Math.hypot(deltaX, deltaY);
  if (baseDistance < 1) {
    return { ...camera };
  }

  const angleRad = Math.atan2(deltaY, deltaX) + (yawDeg * Math.PI) / 180;

  return {
    eyeXMm: camera.eyeXMm,
    eyeYMm: camera.eyeYMm,
    fovHorizontalDeg: clampUserCameraFov(camera.fovHorizontalDeg),
    targetXMm: camera.eyeXMm + Math.cos(angleRad) * baseDistance,
    targetYMm: camera.eyeYMm + Math.sin(angleRad) * baseDistance,
  };
}

function pointSegmentDistance(point: Point2D, a: Point2D, b: Point2D): number {
  const deltaX = b.x - a.x;
  const deltaY = b.y - a.y;
  const lengthSq = deltaX * deltaX + deltaY * deltaY;
  if (lengthSq < 1e-9) {
    return Math.hypot(point.x - a.x, point.y - a.y);
  }
  const ratio = Math.max(
    0,
    Math.min(
      1,
      ((point.x - a.x) * deltaX + (point.y - a.y) * deltaY) / lengthSq,
    ),
  );
  return Math.hypot(
    point.x - (a.x + ratio * deltaX),
    point.y - (a.y + ratio * deltaY),
  );
}

function pointPolygonClearance(point: Point2D, polygon: Point2D[]): number {
  if (pointInPolygon(point, polygon)) {
    return 0;
  }
  let best = Infinity;
  for (let index = 0; index < polygon.length; index += 1) {
    best = Math.min(
      best,
      pointSegmentDistance(point, polygon[index], polygon[(index + 1) % polygon.length]),
    );
  }
  return best;
}

function furnitureFootprint(item: FurniturePoint): Point2D[] {
  const width = item.widthMm ?? Math.sqrt(Math.max(item.areaMm2, 0));
  const depth = item.depthMm ?? Math.sqrt(Math.max(item.areaMm2, 0));
  const theta = ((item.frontDeg ?? 0) * Math.PI) / 180;
  const normal = { x: Math.cos(theta), y: Math.sin(theta) };
  const tangent = { x: -normal.y, y: normal.x };
  const halfDepth = depth / 2;
  const halfWidth = width / 2;
  return [
    {
      x: item.xMm - normal.x * halfDepth - tangent.x * halfWidth,
      y: item.yMm - normal.y * halfDepth - tangent.y * halfWidth,
    },
    {
      x: item.xMm + normal.x * halfDepth - tangent.x * halfWidth,
      y: item.yMm + normal.y * halfDepth - tangent.y * halfWidth,
    },
    {
      x: item.xMm + normal.x * halfDepth + tangent.x * halfWidth,
      y: item.yMm + normal.y * halfDepth + tangent.y * halfWidth,
    },
    {
      x: item.xMm - normal.x * halfDepth + tangent.x * halfWidth,
      y: item.yMm - normal.y * halfDepth + tangent.y * halfWidth,
    },
  ];
}

function pointAtRatio(eye: Point2D, target: Point2D, ratio: number): Point2D {
  return {
    x: eye.x + (target.x - eye.x) * ratio,
    y: eye.y + (target.y - eye.y) * ratio,
  };
}

function furnitureAllowsSightline(item: FurniturePoint): boolean {
  return /淋浴|玻璃隔断|玻璃门/.test(item.name ?? "");
}

function bathroomFixtureKind(
  item: FurniturePoint,
): BathroomFixtureKind | null {
  const name = item.name ?? "";
  if (/马桶|坐便/.test(name)) {
    return "toilet";
  }
  if (/洗手台|浴室柜|洗脸盆|洗面盆/.test(name)) {
    return "basin";
  }
  if (/淋浴|浴缸/.test(name)) {
    return "shower";
  }
  return null;
}

function normalizeAngleRad(angle: number): number {
  let normalized = angle;
  while (normalized > Math.PI) {
    normalized -= Math.PI * 2;
  }
  while (normalized < -Math.PI) {
    normalized += Math.PI * 2;
  }
  return normalized;
}

function footprintFitsHorizontalFov(
  camera: UserCamera,
  item: FurniturePoint,
): boolean {
  const direction = Math.atan2(
    camera.targetYMm - camera.eyeYMm,
    camera.targetXMm - camera.eyeXMm,
  );
  const halfFovRad = (camera.fovHorizontalDeg * Math.PI) / 360;
  return furnitureFootprint(item).every((corner) => {
    const angle = Math.atan2(
      corner.y - camera.eyeYMm,
      corner.x - camera.eyeXMm,
    );
    return Math.abs(normalizeAngleRad(angle - direction)) <= halfFovRad;
  });
}

/**
 * 设施的完整占地轮廓必须落入水平视场，中心视线必须留在房内且不穿过高柜或
 * 结构障碍。透明淋浴玻璃不作为遮挡物，但仍会限制眼位不能落入其占地范围。
 */
export function isFurnitureVisibleFromCamera(
  camera: UserCamera,
  item: FurniturePoint,
  roomPolygon: Point2D[],
  furniture: FurniturePoint[] = [],
  obstacles: CameraObstacle[] = [],
): boolean {
  const eye = { x: camera.eyeXMm, y: camera.eyeYMm };
  const target = { x: item.xMm, y: item.yMm };
  if (
    !footprintFitsHorizontalFov(camera, item)
    || !pointInPolygon(target, roomPolygon)
    || !sightlineStaysInsidePolygon(eye, target, roomPolygon)
  ) {
    return false;
  }

  for (const blocker of furniture) {
    if (
      blocker === item
      || furnitureAllowsSightline(blocker)
      || (blocker.heightMm ?? 0) < CAMERA_TARGET_HEIGHT_MM
    ) {
      continue;
    }
    if (!sightlineAvoidsPolygon(
      eye,
      target,
      furnitureFootprint(blocker),
      false,
    )) {
      return false;
    }
  }

  return obstacles.every(
    (obstacle) => obstacle.points.length < 3
      || obstacle.bottomMm >= CAMERA_EYE_HEIGHT_MM
      || obstacle.topMm <= CAMERA_TARGET_HEIGHT_MM
      || sightlineAvoidsPolygon(eye, target, obstacle.points, false),
  );
}

export function visibleBathroomFixtureKinds(
  camera: UserCamera,
  roomPolygon: Point2D[],
  furniture: FurniturePoint[],
  obstacles: CameraObstacle[] = [],
): BathroomFixtureKind[] {
  const visible = new Set<BathroomFixtureKind>();
  for (const item of furniture) {
    const kind = bathroomFixtureKind(item);
    if (
      kind
      && isFurnitureVisibleFromCamera(
        camera,
        item,
        roomPolygon,
        furniture,
        obstacles,
      )
    ) {
      visible.add(kind);
    }
  }
  return (["toilet", "basin", "shower"] as BathroomFixtureKind[])
    .filter((kind) => visible.has(kind));
}

export function sightlineStaysInsidePolygon(
  eye: Point2D,
  target: Point2D,
  polygon: Point2D[],
): boolean {
  const distance = Math.hypot(target.x - eye.x, target.y - eye.y);
  const sampleCount = Math.max(1, Math.ceil(distance / SIGHTLINE_SAMPLE_STEP_MM));
  for (let index = 0; index <= sampleCount; index += 1) {
    if (!pointInPolygon(pointAtRatio(eye, target, index / sampleCount), polygon)) {
      return false;
    }
  }
  return true;
}

function sightlineAvoidsPolygon(
  eye: Point2D,
  target: Point2D,
  polygon: Point2D[],
  allowTargetInside: boolean,
): boolean {
  const targetInside = allowTargetInside && pointPolygonClearance(target, polygon) <= 1;
  const distance = Math.hypot(target.x - eye.x, target.y - eye.y);
  const sampleCount = Math.max(1, Math.ceil(distance / SIGHTLINE_SAMPLE_STEP_MM));
  const lastSample = Math.max(0, Math.floor(sampleCount * 0.95));
  for (let index = 1; index <= lastSample; index += 1) {
    const ratio = index / sampleCount;
    if (
      pointPolygonClearance(pointAtRatio(eye, target, ratio), polygon)
        < SIGHTLINE_OBSTACLE_CLEARANCE_MM
      && !(targetInside && ratio >= 0.7)
    ) {
      return false;
    }
  }
  return true;
}

export function isUserCameraSafe(
  camera: UserCamera,
  roomPolygon: Point2D[],
  furniture: FurniturePoint[] = [],
  obstacles: CameraObstacle[] = [],
  minSeparationMm = 300,
): boolean {
  const coordinates = [
    camera.eyeXMm,
    camera.eyeYMm,
    camera.fovHorizontalDeg,
    camera.targetXMm,
    camera.targetYMm,
  ];
  if (
    !coordinates.every(Number.isFinite)
    || camera.fovHorizontalDeg < MIN_USER_CAMERA_FOV_HORIZONTAL_DEG
    || camera.fovHorizontalDeg > MAX_USER_CAMERA_FOV_HORIZONTAL_DEG
    || roomPolygon.length < 3
  ) {
    return false;
  }
  const eye = { x: camera.eyeXMm, y: camera.eyeYMm };
  const target = { x: camera.targetXMm, y: camera.targetYMm };
  if (
    !pointInPolygon(eye, roomPolygon)
    || !pointInPolygon(target, roomPolygon)
    || Math.hypot(eye.x - target.x, eye.y - target.y) < minSeparationMm
    || !sightlineStaysInsidePolygon(eye, target, roomPolygon)
  ) {
    return false;
  }
  const occupied = [
    ...furniture.map(furnitureFootprint),
    ...obstacles
      .filter(
        (item) => item.points.length >= 3
          && item.bottomMm < CAMERA_EYE_HEIGHT_MM
          && item.topMm > 0,
      )
      .map((item) => item.points),
  ];
  if (
    occupied.some(
      (polygon) => pointPolygonClearance(eye, polygon) < MIN_FURNITURE_CLEARANCE_MM,
    )
  ) {
    return false;
  }
  for (const item of furniture) {
    if (
      (item.heightMm ?? 0) >= CAMERA_TARGET_HEIGHT_MM
      && !furnitureAllowsSightline(item)
      && !sightlineAvoidsPolygon(eye, target, furnitureFootprint(item), true)
    ) {
      return false;
    }
  }
  return obstacles.every(
    (item) => item.points.length < 3
      || item.bottomMm >= CAMERA_EYE_HEIGHT_MM
      || item.topMm <= CAMERA_TARGET_HEIGHT_MM
      || sightlineAvoidsPolygon(eye, target, item.points, false),
  );
}

function navigationGrid(polygon: Point2D[]): Point2D[] {
  const xs = polygon.map((point) => point.x);
  const ys = polygon.map((point) => point.y);
  const minX = Math.min(...xs);
  const maxX = Math.max(...xs);
  const minY = Math.min(...ys);
  const maxY = Math.max(...ys);
  const ratios = [0.5, 0.35, 0.65, 0.2, 0.8];
  const points: Point2D[] = [];
  for (const yRatio of ratios) {
    for (const xRatio of ratios) {
      const point = {
        x: minX + (maxX - minX) * xRatio,
        y: minY + (maxY - minY) * yRatio,
      };
      if (pointInPolygon(point, polygon)) {
        points.push(point);
      }
    }
  }
  return points;
}

function furnitureFocusPoint(
  furniture: FurniturePoint[],
  polygon: Point2D[],
): Point2D | null {
  const centers = furniture.filter((item) =>
    Number.isFinite(item.xMm) && Number.isFinite(item.yMm),
  );
  if (centers.length === 0) {
    return null;
  }
  const focus = {
    x: centers.reduce((sum, item) => sum + item.xMm, 0) / centers.length,
    y: centers.reduce((sum, item) => sum + item.yMm, 0) / centers.length,
  };
  return pointInPolygon(focus, polygon) ? focus : null;
}

function visibleFurnitureCount(
  camera: UserCamera,
  polygon: Point2D[],
  targets: FurniturePoint[],
  blockers: FurniturePoint[],
  obstacles: CameraObstacle[],
): number {
  return targets.filter((item) =>
    isFurnitureVisibleFromCamera(
      camera,
      item,
      polygon,
      blockers,
      obstacles,
    ),
  ).length;
}

/**
 * 找到唯一的3D导航起点。卫生间按可见设施种类、可见设施数量排序；其他房间
 * 保持简单的家具聚焦安全起点。用户仍可自行旋转/缩放并提交当前相机。
 */
export function roomNavigationStartCamera(
  polygon: Point2D[],
  furniture: FurniturePoint[] = [],
  obstacles: CameraObstacle[] = [],
): UserCamera | null {
  if (polygon.length < 3) {
    return null;
  }
  const points = navigationGrid(polygon);
  const bathroomFixtures = furniture.filter((item) =>
    bathroomFixtureKind(item) !== null,
  );
  const focusFurniture = bathroomFixtures.length > 0
    ? bathroomFixtures
    : furniture;
  const furnitureFocus = furnitureFocusPoint(focusFurniture, polygon);
  const targets = furnitureFocus ? [furnitureFocus, ...points] : points;
  let bestBathroomCamera: UserCamera | null = null;
  let bestBathroomScore = -Infinity;
  for (const target of targets) {
    const eyes = [...points].sort((left, right) =>
      Math.hypot(right.x - target.x, right.y - target.y)
      - Math.hypot(left.x - target.x, left.y - target.y),
    );
    for (const eye of eyes) {
      for (const fovHorizontalDeg of [
        DEFAULT_USER_CAMERA_FOV_HORIZONTAL_DEG,
        MAX_USER_CAMERA_FOV_HORIZONTAL_DEG,
      ]) {
        const camera = {
          eyeXMm: eye.x,
          eyeYMm: eye.y,
          fovHorizontalDeg,
          targetXMm: target.x,
          targetYMm: target.y,
        };
        if (!isUserCameraSafe(camera, polygon, furniture, obstacles, 1000)) {
          continue;
        }
        if (bathroomFixtures.length === 0) {
          return camera;
        }
        const visibleKinds = visibleBathroomFixtureKinds(
          camera,
          polygon,
          furniture,
          obstacles,
        ).length;
        const visibleFixtures = visibleFurnitureCount(
          camera,
          polygon,
          bathroomFixtures,
          furniture,
          obstacles,
        );
        const distance = Math.hypot(eye.x - target.x, eye.y - target.y);
        const score =
          visibleKinds * 1_000_000
          + visibleFixtures * 10_000
          + distance
          - (fovHorizontalDeg - DEFAULT_USER_CAMERA_FOV_HORIZONTAL_DEG);
        if (score > bestBathroomScore) {
          bestBathroomScore = score;
          bestBathroomCamera = camera;
        }
      }
    }
  }
  return bestBathroomCamera;
}
