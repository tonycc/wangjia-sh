// 渲染机位预设(渲染前 3D 预览):基于房间「最深内点」取景——注视点=离墙最远的内点
// (房间最开阔处),相机站在离墙有余量的内点、朝注视点看,视线穿过房间纵深,能看到两面墙
// +地顶+家具关系,是室内效果图的主图视角。返回 2 个从注视点两侧「对望」的互补机位。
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

export function roomCameraPresets(polygon: Point2D[], maxCount = 2): CameraPreset[] {
  if (polygon.length < 3) {
    return [];
  }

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
  if (interior.length === 0) {
    return [];
  }

  // 注视点 = 最深内点(离墙最远、房间最开阔处):视线朝它穿过纵深,构图自然
  let deepest = interior[0];
  for (const entry of interior) {
    if (entry.depth > deepest.depth) {
      deepest = entry;
    }
  }
  const target = deepest.point;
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

function unitFrom(from: Point2D, to: Point2D): Point2D {
  const dx = to.x - from.x;
  const dy = to.y - from.y;
  const length = Math.hypot(dx, dy);
  return length < 1e-6 ? { x: 0, y: 0 } : { x: dx / length, y: dy / length };
}
