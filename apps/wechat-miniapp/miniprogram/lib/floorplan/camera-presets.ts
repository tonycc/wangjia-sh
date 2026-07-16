// 出图机位(平视效果图):注视点=房内占地最大那件家具(主角,如沙发/床;让它居中而非对着空
// 地板;无家具退回「最深内点」),相机站在离注视点最远、离墙有余量的内点,朝主角看——3/4 对角
// 构图。返回 2 个「对望」的互补机位。眼高在小程序与后端(camera_for_room)都冻结 1.5m。
// 注:浏览用的"俯视全景"是另一套相机(structure-viewer-3d roomOverview),不受此约束。
//
// 用内点网格而非多边形顶点:真实户型的飘窗凸台/AC 凹角会制造大量假「墙角」,顶点法不鲁棒;
// 内点网格 + 边界距离对复杂形状稳定。坐标世界毫米,直接作为 RoomCameraOverride 提交后端。
import type { Point2D } from "./geometry";
import { pointInPolygon } from "./geometry";

export type CameraPreset = {
  eyeXMm: number;
  eyeYMm: number;
  targetXMm: number;
  targetYMm: number;
};

// 房内一件家具的平面位置 + 占地面积(用于按面积加权求"主角"重心作注视点)
export type FurniturePoint = { areaMm2: number; xMm: number; yMm: number };

// 俯视全景机位(浏览用,非出图):平面站位在墙角、抬高俯瞰,含注视点高度与水平 FOV。
// 不受后端 camera_for_room 眼高冻结约束(纯小程序预览,不提交后端)。
export type OverviewCamera = {
  eyeXMm: number;
  eyeYMm: number;
  eyeHeightMm: number; // 相机抬高(墙半高之上,俯瞰整房)
  targetXMm: number;
  targetYMm: number;
  targetHeightMm: number; // 注视房心略低处,画面里家具占比更足
  fovDeg: number; // 水平 FOV
};

const INTERIOR_GRID = 16; // 手机端够密(后端 32);预设只需构图近似
const MIN_WALL_CLEARANCE_MM = 300; // 相机离墙余量,避免贴墙/怼家具
const MIN_EYE_TARGET_SEPARATION_MM = 1200; // eye 到注视点最小间距,保证纵深、不贴脸
const MIN_PRESET_SEPARATION_MM = 1200; // 两机位 eye 去重(太近视为同一视角)

// 自适应水平 FOV:相机离注视点越近(小房间退不开)越广,补偿"框不住全景";
// 大房间保持 baseFovDeg(60°≈30mm 自然)。与后端 perspective._adaptive_fov_deg 同公式,
// 保证预览=出图。
const FOV_NEAR_DEG = 86;
const FOV_D_NEAR_MM = 1600; // eye→target ≤ 此值用 FOV_NEAR_DEG
const FOV_D_FAR_MM = 3500; // ≥ 此值用 baseFovDeg

// 俯视全景相机参数(harness 三房型 3.2×4 / 4.5×5.5 / 5.5×4.5 验证够框整房)
const OVERVIEW_EYE_HEIGHT_MM = 2400; // 抬到墙半高之上俯瞰
const OVERVIEW_TARGET_HEIGHT_MM = 800; // 注视房心略低处
const OVERVIEW_FOV_DEG = 62; // 水平 FOV
const OVERVIEW_CORNER_INSET_MM = 300; // 角点离墙内缩余量

export function adaptiveFovDeg(preset: CameraPreset, baseFovDeg = 60): number {
  const d = Math.hypot(preset.eyeXMm - preset.targetXMm, preset.eyeYMm - preset.targetYMm);
  if (d <= FOV_D_NEAR_MM) {
    return FOV_NEAR_DEG;
  }
  if (d >= FOV_D_FAR_MM) {
    return baseFovDeg;
  }
  const t = (d - FOV_D_NEAR_MM) / (FOV_D_FAR_MM - FOV_D_NEAR_MM);
  return FOV_NEAR_DEG + (baseFovDeg - FOV_NEAR_DEG) * t;
}

function pointSegmentDistance(point: Point2D, a: Point2D, b: Point2D): number {
  const deltaX = b.x - a.x;
  const deltaY = b.y - a.y;
  const lengthSq = deltaX * deltaX + deltaY * deltaY;
  if (lengthSq < 1e-9) {
    return Math.hypot(point.x - a.x, point.y - a.y);
  }
  const t = Math.max(
    0,
    Math.min(1, ((point.x - a.x) * deltaX + (point.y - a.y) * deltaY) / lengthSq),
  );
  return Math.hypot(point.x - (a.x + t * deltaX), point.y - (a.y + t * deltaY));
}

function distanceToBoundary(point: Point2D, polygon: Point2D[]): number {
  let best = Infinity;
  for (let i = 0; i < polygon.length; i += 1) {
    const distance = pointSegmentDistance(point, polygon[i], polygon[(i + 1) % polygon.length]);
    if (distance < best) {
      best = distance;
    }
  }
  return best;
}

function toPreset(eye: Point2D, target: Point2D): CameraPreset {
  return { eyeXMm: eye.x, eyeYMm: eye.y, targetXMm: target.x, targetYMm: target.y };
}

// 房内内点网格(每点带到边界的最小距离=纵深):飘窗凸台/AC 凹角会制造假顶点,
// 网格 + 边界距离对复杂/凹形户型鲁棒。出图机位与俯视全景共用。
function interiorGrid(polygon: Point2D[]): { depth: number; point: Point2D }[] {
  const xs = polygon.map((point) => point.x);
  const ys = polygon.map((point) => point.y);
  const minX = Math.min(...xs);
  const maxX = Math.max(...xs);
  const minY = Math.min(...ys);
  const maxY = Math.max(...ys);
  const stepX = (maxX - minX) / INTERIOR_GRID;
  const stepY = (maxY - minY) / INTERIOR_GRID;

  const interior: { depth: number; point: Point2D }[] = [];
  for (let i = 0; i <= INTERIOR_GRID; i += 1) {
    for (let j = 0; j <= INTERIOR_GRID; j += 1) {
      const candidate = { x: minX + stepX * i, y: minY + stepY * j };
      if (pointInPolygon(candidate, polygon)) {
        interior.push({ depth: distanceToBoundary(candidate, polygon), point: candidate });
      }
    }
  }
  return interior;
}

export function roomCameraPresets(
  polygon: Point2D[],
  furniture: FurniturePoint[] = [],
  maxCount = 2,
): CameraPreset[] {
  if (polygon.length < 3) {
    return [];
  }

  const interior = interiorGrid(polygon);
  if (interior.length === 0) {
    return [];
  }

  // 最深内点(最开阔处):无家具时作注视点,并用其纵深算离墙余量
  let deepest = interior[0];
  for (const entry of interior) {
    if (entry.depth > deepest.depth) {
      deepest = entry;
    }
  }
  // 注视点:有家具 → 占地最大那件家具(主角,夹到最近内点保证在房内),让主角居中;
  // 无家具 → 最深内点。相机随后站到离注视点最远的内点(3/4 对角看主角)。
  let target = deepest.point;
  const hero = largestFurniture(furniture);
  if (hero) {
    target = nearestInteriorPoint(hero, interior);
  }
  const clearance = Math.min(MIN_WALL_CLEARANCE_MM, deepest.depth * 0.8);
  const candidates = interior
    .filter((entry) => entry.depth >= clearance)
    .map((entry) => entry.point)
    .filter(
      (point) =>
        Math.hypot(point.x - target.x, point.y - target.y) >= MIN_EYE_TARGET_SEPARATION_MM,
    );
  if (candidates.length === 0) {
    return [];
  }

  // 主视角 = 离注视点最远的站位(纵深最大,前几轮真机验证过的好构图)
  let primary = candidates[0];
  for (const point of candidates) {
    if (Math.hypot(point.x - target.x, point.y - target.y)
      > Math.hypot(primary.x - target.x, primary.y - target.y)) {
      primary = point;
    }
  }

  // 备选 = 与主视角「隔着注视点对望」张角最大的站位(方位明显不同、都朝纵深)
  const vPrimary = unitFrom(target, primary);
  let secondary: Point2D | null = null;
  let widestAngle = -1;
  for (const point of candidates) {
    if (Math.hypot(point.x - primary.x, point.y - primary.y) < MIN_PRESET_SEPARATION_MM) {
      continue;
    }
    const v = unitFrom(target, point);
    const angle = vPrimary.x * v.x + vPrimary.y * v.y; // 点积,越小(越接近 -1)越对望
    if (secondary === null || angle < widestAngle) {
      widestAngle = angle;
      secondary = point;
    }
  }

  const presets = [toPreset(primary, target)];
  if (secondary && maxCount > 1) {
    presets.push(toPreset(secondary, target));
  }
  return presets;
}

// 浏览用「俯视全景」机位:站在离主角最远的墙角、抬到 2.4m 俯瞰房心,近墙落镜头背后不挡视线,
// 一眼看全地板+全部家具+房间轮廓。与出图平视机位互补(那套瞄主角居中、眼高 1.5m 冻结)。
export function roomOverviewCamera(
  polygon: Point2D[],
  furniture: FurniturePoint[] = [],
): OverviewCamera | null {
  if (polygon.length < 3) {
    return null;
  }
  const interior = interiorGrid(polygon);
  if (interior.length === 0) {
    return null;
  }

  const xs = polygon.map((point) => point.x);
  const ys = polygon.map((point) => point.y);
  const minX = Math.min(...xs);
  const maxX = Math.max(...xs);
  const minY = Math.min(...ys);
  const maxY = Math.max(...ys);
  const centerX = (minX + maxX) / 2;
  const centerY = (minY + maxY) / 2;

  // 参照点:占地最大那件家具(主角);无家具用房心。相机选离它最远的角 → 主角落前景。
  const hero = largestFurniture(furniture) ?? { x: centerX, y: centerY };
  const inset = OVERVIEW_CORNER_INSET_MM;
  const corners = [
    { x: minX + inset, y: minY + inset },
    { x: maxX - inset, y: minY + inset },
    { x: maxX - inset, y: maxY - inset },
    { x: minX + inset, y: maxY - inset },
  ].map((corner) => nearestInteriorPoint(corner, interior)); // 夹到内点,凹形户型鲁棒

  let eye = corners[0];
  for (const corner of corners) {
    if (
      Math.hypot(corner.x - hero.x, corner.y - hero.y)
      > Math.hypot(eye.x - hero.x, eye.y - hero.y)
    ) {
      eye = corner;
    }
  }
  const target = nearestInteriorPoint({ x: centerX, y: centerY }, interior);

  return {
    eyeXMm: eye.x,
    eyeYMm: eye.y,
    eyeHeightMm: OVERVIEW_EYE_HEIGHT_MM,
    targetXMm: target.x,
    targetYMm: target.y,
    targetHeightMm: OVERVIEW_TARGET_HEIGHT_MM,
    fovDeg: OVERVIEW_FOV_DEG,
  };
}

function unitFrom(from: Point2D, to: Point2D): Point2D {
  const dx = to.x - from.x;
  const dy = to.y - from.y;
  const length = Math.hypot(dx, dy);
  return length < 1e-6 ? { x: 0, y: 0 } : { x: dx / length, y: dy / length };
}

// 占地最大的那件家具(=主角,如沙发/床)的位置;无家具返回 null。
// 用"最大单件"而非重心:多家具房间(客厅沙发+餐桌+柜)重心会落到中间空地,镜头就框不住主角。
function largestFurniture(furniture: FurniturePoint[]): Point2D | null {
  let best: FurniturePoint | null = null;
  for (const item of furniture) {
    if (!best || item.areaMm2 > best.areaMm2) {
      best = item;
    }
  }
  return best ? { x: best.xMm, y: best.yMm } : null;
}

// 把注视点夹到最近的内点(保证落在房内,复杂/凹形户型也鲁棒)
function nearestInteriorPoint(target: Point2D, interior: { point: Point2D }[]): Point2D {
  let best = interior[0].point;
  let bestDistance = Infinity;
  for (const entry of interior) {
    const distance = Math.hypot(entry.point.x - target.x, entry.point.y - target.y);
    if (distance < bestDistance) {
      bestDistance = distance;
      best = entry.point;
    }
  }
  return best;
}
