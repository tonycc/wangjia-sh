// 渲染机位预设(渲染前 3D 预览):移植后端 camera_for_room 启发式的轻量版——
// 内点网格 + 最深内点为 target、离墙有余量且离 target 最远的内点为 eye,
// 保证预设 1 与产线默认机位近似同构图;其余预设为环视远端候选(间距去重)。
// 坐标全程世界毫米,可直接作为 RoomCameraOverride 提交后端。
import type { Point2D } from "./geometry";
import { pointInPolygon } from "./geometry";

export type CameraPreset = {
  eyeXMm: number;
  eyeYMm: number;
  targetXMm: number;
  targetYMm: number;
};

// 网格 16(后端 32)在手机端够密:预设只需构图近似,精确校验在后端
const INTERIOR_GRID = 16;
const MIN_WALL_CLEARANCE_MM = 300;
const MIN_PRESET_SEPARATION_MM = 800; // 预设机位间去重距离
const MIN_EYE_TARGET_SEPARATION_MM = 320; // 略高于后端 300mm 下限,避免边界抖动被拒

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

export function roomCameraPresets(polygon: Point2D[], maxCount = 4): CameraPreset[] {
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
    )
    .sort(
      (a, b) =>
        Math.hypot(b.x - target.x, b.y - target.y)
        - Math.hypot(a.x - target.x, a.y - target.y),
    );

  const presets: CameraPreset[] = [];
  for (const eye of candidates) {
    if (presets.length >= maxCount) {
      break;
    }
    const farFromChosen = presets.every(
      (preset) =>
        Math.hypot(eye.x - preset.eyeXMm, eye.y - preset.eyeYMm) >= MIN_PRESET_SEPARATION_MM,
    );

    if (!farFromChosen) {
      continue;
    }
    presets.push({
      eyeXMm: eye.x,
      eyeYMm: eye.y,
      targetXMm: target.x,
      targetYMm: target.y,
    });
  }

  return presets;
}
