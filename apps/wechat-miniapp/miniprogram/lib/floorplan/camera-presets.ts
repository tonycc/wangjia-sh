// 出图机位(平视效果图):每个空间只保留一个最高分视角。通用空间按房间类型语义选
// 「主角」(客厅→沙发/书房→书桌…,无匹配退「占地最大那件」)；卧室优先完整框入
// 床、床头柜、衣柜等家具，再兼顾房心。真实窗墙只在不降低家具覆盖率时次级加分。
// 所有机位都要求视线线段完整留在房间内、眼位避开家具占地,避免凹形房间穿墙和镜头钻进家具。
// 眼高在小程序与后端(camera_for_room)都冻结 1.5m。
// 注:浏览用的"俯视全景"是另一套相机(structure-viewer-3d roomOverview),不受此约束。
//
// 用内点网格而非多边形顶点:真实户型的飘窗凸台/AC 凹角会制造大量假「墙角」,顶点法不鲁棒;
// 内点网格 + 边界距离对复杂形状稳定。坐标世界毫米,直接作为 RoomCameraOverride 提交后端。
import type { Point2D } from "./geometry";
import { pointInPolygon, rayPolygonIntersection } from "./geometry";

export type CameraPreset = {
  eyeXMm: number;
  eyeYMm: number;
  targetXMm: number;
  targetYMm: number;
};

// 房内一件家具的平面位置 + 占地面积；
// name/frontDeg(世界系正面法向,0=+x)用于语义选主角与站位朝向评分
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
const PREFERRED_WALL_CLEARANCE_MM = 600; // 优先保证广角镜头两侧不贴墙
const RELAXED_WALL_CLEARANCE_MM = 300; // 极小空间无严格候选时的保底余量
const MIN_EYE_TARGET_SEPARATION_MM = 1200; // eye 到注视点最小间距,保证纵深、不贴脸
const BEDROOM_MIN_EYE_TARGET_SEPARATION_MM = 3000; // 卧室优先拉远，避免床垫近景
const PREFERRED_FURNITURE_CLEARANCE_MM = 500; // 避免衣柜等高大家具贴住镜头
const RELAXED_FURNITURE_CLEARANCE_MM = 180; // 严格净空无解时仍不进入家具占地
const SIGHTLINE_SAMPLE_STEP_MM = 50; // 按实际长度采样,避免长视线跨过窄凹口/柱体
const CAMERA_TARGET_HEIGHT_MM = 1200;
const CAMERA_EYE_HEIGHT_MM = 1500;
const SIGHTLINE_OBSTACLE_CLEARANCE_MM = 120;

// 站位评分(取代单纯"离主角最远"):朝向对齐 + 距离带。
// 通用空间保持 3m 中景；卧室改用 4m 环境人像式构图，注视点以床和家具群为主、
// 房心为辅。窗墙不参与注视点，只在家具覆盖率相当时作为次级构图加分。
const EYE_DIST_IDEAL_MM = 3000;
const BEDROOM_EYE_DIST_IDEAL_MM = 4000;
const EYE_DIST_WEIGHT = 0.5;
const EYE_FRONT_WEIGHT = 1500;
const EYE_OPENNESS_WEIGHT = 0.4;
const EYE_OPENNESS_CAP_MM = 1500;
const BEDROOM_HERO_TARGET_WEIGHT = 0.45;
const BEDROOM_FURNITURE_TARGET_WEIGHT = 0.4;
const BEDROOM_FURNITURE_FRAMING_WEIGHT = 5200;
const BEDROOM_FURNITURE_COUNT_WEIGHT = 1800;
const BEDROOM_WINDOW_FRAMING_WEIGHT = 250;

// 主角语义表:按房间类型选视觉主体(关键词按序优先,类内取占地最大),无匹配退最大件
const HERO_KEYWORDS_BY_ROOM: [RegExp, string[]][] = [
  [/卧室|主卧|次卧/, ["床"]],
  [/客厅|起居室/, ["沙发"]],
  [/餐厅/, ["餐桌"]],
  [/书房|办公/, ["书桌", "桌"]],
  [/厨房/, ["橱柜", "灶台", "冰箱"]],
  [/卫生间|浴室/, ["洗手台", "浴室柜", "马桶", "浴缸"]],
  [/衣帽间|衣柜/, ["衣柜"]],
];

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

// eye/target 均在多边形内仍不足以保证凹形房间不穿墙；对整条视线做等距采样。
// 该函数也供 3D 预览的手势偏航钳制复用。
export function sightlineStaysInsidePolygon(
  eye: Point2D,
  target: Point2D,
  polygon: Point2D[],
): boolean {
  const distance = Math.hypot(target.x - eye.x, target.y - eye.y);
  const sampleCount = Math.max(1, Math.ceil(distance / SIGHTLINE_SAMPLE_STEP_MM));
  for (let index = 0; index <= sampleCount; index += 1) {
    const ratio = index / sampleCount;
    const point = {
      x: eye.x + (target.x - eye.x) * ratio,
      y: eye.y + (target.y - eye.y) * ratio,
    };
    if (!pointInPolygon(point, polygon)) {
      return false;
    }
  }
  return true;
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

function pointFurnitureClearance(point: Point2D, item: FurniturePoint): number {
  return pointPolygonClearance(point, furnitureFootprint(item));
}

function eyeFurnitureClearance(point: Point2D, furniture: FurniturePoint[]): number {
  if (furniture.length === 0) {
    return EYE_OPENNESS_CAP_MM;
  }
  return Math.min(...furniture.map((item) => pointFurnitureClearance(point, item)));
}

function pointAtRatio(eye: Point2D, target: Point2D, ratio: number): Point2D {
  return {
    x: eye.x + (target.x - eye.x) * ratio,
    y: eye.y + (target.y - eye.y) * ratio,
  };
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
  // 末端 5% 是注视对象表面；非目标障碍仍会在此前被检出。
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

export function isCameraPresetSafe(
  camera: CameraPreset,
  roomPolygon: Point2D[],
  furniture: FurniturePoint[] = [],
  obstacles: CameraObstacle[] = [],
  minSeparationMm = 300,
): boolean {
  const coordinates = [
    camera.eyeXMm,
    camera.eyeYMm,
    camera.targetXMm,
    camera.targetYMm,
  ];
  if (!coordinates.every(Number.isFinite) || roomPolygon.length < 3) {
    return false;
  }
  const eye = { x: camera.eyeXMm, y: camera.eyeYMm };
  const target = { x: camera.targetXMm, y: camera.targetYMm };
  if (
    !pointInPolygon(eye, roomPolygon)
    || !pointInPolygon(target, roomPolygon)
    || Math.hypot(eye.x - target.x, eye.y - target.y) < minSeparationMm
    || !sightlineStaysInsidePolygon(eye, target, roomPolygon)
    || eyeFurnitureClearance(eye, furniture) < RELAXED_FURNITURE_CLEARANCE_MM
  ) {
    return false;
  }
  for (const obstacle of obstacles) {
    if (
      obstacle.points.length >= 3
      && obstacle.bottomMm < CAMERA_EYE_HEIGHT_MM
      && obstacle.topMm > 0
      && pointPolygonClearance(eye, obstacle.points) < RELAXED_FURNITURE_CLEARANCE_MM
    ) {
      return false;
    }
  }
  for (const item of furniture) {
    if (
      (item.heightMm ?? 0) >= CAMERA_TARGET_HEIGHT_MM
      && !sightlineAvoidsPolygon(eye, target, furnitureFootprint(item), true)
    ) {
      return false;
    }
  }
  for (const obstacle of obstacles) {
    if (
      obstacle.points.length >= 3
      && obstacle.bottomMm < CAMERA_EYE_HEIGHT_MM
      && obstacle.topMm > CAMERA_TARGET_HEIGHT_MM
      && !sightlineAvoidsPolygon(eye, target, obstacle.points, false)
    ) {
      return false;
    }
  }
  return true;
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
  roomLabel?: string,
  obstacles: CameraObstacle[] = [],
  windowMidpoints: Point2D[] = [],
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
  const isBedroom = Boolean(roomLabel && /卧室|主卧|次卧/.test(roomLabel));
  // 通用空间注视语义主角；卧室注视点以床和家具群中心为主、房间开阔处为辅。
  // 真实窗墙不参与注视点，避免镜头为了追窗而漏掉床头柜或衣柜。
  let target = deepest.point;
  const hero = selectHero(furniture, roomLabel);
  if (hero) {
    const furnitureFocus = isBedroom ? furnitureGroupFocus(furniture) : null;
    const heroWeight = isBedroom ? BEDROOM_HERO_TARGET_WEIGHT : 1;
    const furnitureWeight = furnitureFocus ? BEDROOM_FURNITURE_TARGET_WEIGHT : 0;
    const deepestWeight = 1 - heroWeight - furnitureWeight;
    target = nearestInteriorPoint(
      {
        x:
          hero.xMm * heroWeight
          + deepest.point.x * deepestWeight
          + (furnitureFocus?.x ?? 0) * furnitureWeight,
        y:
          hero.yMm * heroWeight
          + deepest.point.y * deepestWeight
          + (furnitureFocus?.y ?? 0) * furnitureWeight,
      },
      interior,
    );
  }
  const heroPos = hero ? { x: hero.xMm, y: hero.yMm } : null;
  const heroFront =
    hero && typeof hero.frontDeg === "number" && Number.isFinite(hero.frontDeg)
      ? {
          x: Math.cos((hero.frontDeg * Math.PI) / 180),
          y: Math.sin((hero.frontDeg * Math.PI) / 180),
        }
      : null;
  const candidateEntries = (
    wallClearance: number,
    furnitureClearance: number,
    minSeparationMm: number,
  ): { depth: number; furnitureClearance: number; point: Point2D }[] =>
    interior
      .filter((entry) => entry.depth >= wallClearance)
      .map((entry) => ({
        ...entry,
        furnitureClearance: eyeFurnitureClearance(entry.point, furniture),
      }))
      .filter(
        (entry) =>
          entry.furnitureClearance >= furnitureClearance
          && Math.hypot(entry.point.x - target.x, entry.point.y - target.y)
            >= minSeparationMm
          && isCameraPresetSafe(
            toPreset(entry.point, target),
            polygon,
            furniture,
            obstacles,
            minSeparationMm,
          ),
      );

  const preferredWallClearance = Math.min(
    PREFERRED_WALL_CLEARANCE_MM,
    deepest.depth * 0.8,
  );
  let candidates = candidateEntries(
    preferredWallClearance,
    PREFERRED_FURNITURE_CLEARANCE_MM,
    isBedroom
      ? BEDROOM_MIN_EYE_TARGET_SEPARATION_MM
      : MIN_EYE_TARGET_SEPARATION_MM,
  );
  if (candidates.length === 0) {
    const relaxedWallClearance = Math.min(
      RELAXED_WALL_CLEARANCE_MM,
      deepest.depth * 0.8,
    );
    candidates = candidateEntries(
      relaxedWallClearance,
      PREFERRED_FURNITURE_CLEARANCE_MM,
      isBedroom
        ? BEDROOM_MIN_EYE_TARGET_SEPARATION_MM
        : MIN_EYE_TARGET_SEPARATION_MM,
    );
  }
  if (candidates.length === 0) {
    const relaxedWallClearance = Math.min(
      RELAXED_WALL_CLEARANCE_MM,
      deepest.depth * 0.8,
    );
    candidates = candidateEntries(
      relaxedWallClearance,
      RELAXED_FURNITURE_CLEARANCE_MM,
      isBedroom
        ? BEDROOM_MIN_EYE_TARGET_SEPARATION_MM
        : MIN_EYE_TARGET_SEPARATION_MM,
    );
  }
  // 极小卧室无法拉到 3m 时仍保留安全机位，不让空间失去渲染入口。
  if (candidates.length === 0 && isBedroom) {
    const relaxedWallClearance = Math.min(
      RELAXED_WALL_CLEARANCE_MM,
      deepest.depth * 0.8,
    );
    candidates = candidateEntries(
      relaxedWallClearance,
      PREFERRED_FURNITURE_CLEARANCE_MM,
      MIN_EYE_TARGET_SEPARATION_MM,
    );
  }
  if (candidates.length === 0 && isBedroom) {
    const relaxedWallClearance = Math.min(
      RELAXED_WALL_CLEARANCE_MM,
      deepest.depth * 0.8,
    );
    candidates = candidateEntries(
      relaxedWallClearance,
      RELAXED_FURNITURE_CLEARANCE_MM,
      MIN_EYE_TARGET_SEPARATION_MM,
    );
  }
  if (candidates.length === 0) {
    return [];
  }

  // 卧室先以高权重最大化家具面积与件数覆盖，再比较朝向、距离和镜头净空；
  // 真实窗墙只提供很小的同分加分，不能反向牺牲核心家具。
  let primary = candidates[0].point;
  let primaryScore = -Infinity;
  for (const entry of candidates) {
    const openness =
      Math.min(entry.depth, EYE_OPENNESS_CAP_MM)
      + Math.min(entry.furnitureClearance, EYE_OPENNESS_CAP_MM);
    const score =
      scoreEyePoint(
        entry.point,
        target,
        heroPos,
        heroFront,
        isBedroom ? BEDROOM_EYE_DIST_IDEAL_MM : EYE_DIST_IDEAL_MM,
      )
      + (
        isBedroom
          ? furnitureFramingScore(entry.point, target, furniture)
            + windowFramingScore(entry.point, target, windowMidpoints)
          : 0
      )
      + openness * EYE_OPENNESS_WEIGHT;
    if (score > primaryScore) {
      primaryScore = score;
      primary = entry.point;
    }
  }

  return [toPreset(primary, target)];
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

// 家具名匹配语义关键词;"床"需排除"床头柜"(与 buildFurnitureModelGroup 同口径)
function furnitureNameMatches(name: string, keyword: string): boolean {
  if (keyword === "床" && name.includes("床头柜")) {
    return false;
  }
  return name.includes(keyword);
}

// 主角判定:先按房间类型语义表选(如卧室→床,类内取占地最大),无匹配退「占地最大那件」。
// 用"最大单件"而非重心:多家具房间(客厅沙发+餐桌+柜)重心会落到中间空地,镜头就框不住主角。
function selectHero(furniture: FurniturePoint[], roomLabel?: string): FurniturePoint | null {
  if (roomLabel) {
    for (const [roomPattern, keywords] of HERO_KEYWORDS_BY_ROOM) {
      if (!roomPattern.test(roomLabel)) {
        continue;
      }
      for (const keyword of keywords) {
        const matches = furniture.filter(
          (item) => item.name !== undefined && furnitureNameMatches(item.name, keyword),
        );
        if (matches.length > 0) {
          return matches.reduce((best, item) => (item.areaMm2 > best.areaMm2 ? item : best));
        }
      }
    }
  }
  return furniture.reduce<FurniturePoint | null>(
    (best, item) => (best === null || item.areaMm2 > best.areaMm2 ? item : best),
    null,
  );
}

function furnitureGroupFocus(furniture: FurniturePoint[]): Point2D | null {
  if (furniture.length === 0) {
    return null;
  }
  const footprint = furniture.flatMap((item) => furnitureFootprint(item));
  const xs = footprint.map((point) => point.x);
  const ys = footprint.map((point) => point.y);
  return {
    x: (Math.min(...xs) + Math.max(...xs)) / 2,
    y: (Math.min(...ys) + Math.max(...ys)) / 2,
  };
}

// 站位评分:朝向对齐(站主角正面半球,+EYE_FRONT_WEIGHT×点积)+
// 距离带(-|d-3m|×权重,过远主角显小、过近贴脸)。无主角时只剩距离项。
function scoreEyePoint(
  point: Point2D,
  target: Point2D,
  hero: Point2D | null,
  heroFront: Point2D | null,
  idealDistanceMm = EYE_DIST_IDEAL_MM,
): number {
  const d = Math.hypot(point.x - target.x, point.y - target.y);
  let score = -Math.abs(d - idealDistanceMm) * EYE_DIST_WEIGHT;
  if (hero && heroFront) {
    const toEye = unitFrom(hero, point);
    score += EYE_FRONT_WEIGHT * (toEye.x * heroFront.x + toEye.y * heroFront.y);
  }
  return score;
}

function windowFramingScore(
  eye: Point2D,
  target: Point2D,
  windowMidpoints: Point2D[],
): number {
  if (windowMidpoints.length === 0) {
    return 0;
  }
  const camera = toPreset(eye, target);
  const baseAngle = Math.atan2(target.y - eye.y, target.x - eye.x);
  const halfFov = (adaptiveFovDeg(camera) * Math.PI) / 360;
  let best = 0;
  for (const window of windowMidpoints) {
    const delta = angleDeltaFrom(baseAngle, eye, window);
    if (delta <= halfFov) {
      best = Math.max(
        best,
        BEDROOM_WINDOW_FRAMING_WEIGHT * (1 - delta / Math.max(halfFov, 1e-6)),
      );
    }
  }
  return best;
}

function furnitureFramingScore(
  eye: Point2D,
  target: Point2D,
  furniture: FurniturePoint[],
): number {
  if (furniture.length === 0) {
    return 0;
  }
  const camera = toPreset(eye, target);
  const baseAngle = Math.atan2(target.y - eye.y, target.x - eye.x);
  const halfFov = (adaptiveFovDeg(camera) * Math.PI) / 360;
  const totalArea = furniture.reduce(
    (sum, item) => sum + Math.max(item.areaMm2, 1),
    0,
  );
  let framedArea = 0;
  let framedCount = 0;
  for (const item of furniture) {
    const corners = furnitureFootprint(item);
    const fullyFramed = corners.every(
      (corner) => angleDeltaFrom(baseAngle, eye, corner) <= halfFov * 0.95,
    );
    const centerFramed =
      angleDeltaFrom(baseAngle, eye, { x: item.xMm, y: item.yMm }) <= halfFov;
    if (fullyFramed) {
      framedArea += Math.max(item.areaMm2, 1);
      framedCount += 1;
    } else if (centerFramed) {
      framedArea += Math.max(item.areaMm2, 1) * 0.45;
    }
  }
  return (
    BEDROOM_FURNITURE_FRAMING_WEIGHT * (framedArea / totalArea)
    + BEDROOM_FURNITURE_COUNT_WEIGHT * (framedCount / furniture.length)
  );
}

function angleDeltaFrom(baseAngle: number, origin: Point2D, point: Point2D): number {
  const angle = Math.atan2(point.y - origin.y, point.x - origin.x);
  let delta = Math.abs(angle - baseAngle) % (2 * Math.PI);
  if (delta > Math.PI) {
    delta = 2 * Math.PI - delta;
  }
  return delta;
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

// ── 机位语义文案(render-space-plan 视角信息卡) ────────────────────────────
// 倾向性描述而非确定性承诺("主要朝向/预计包含");纯前端确定性规则,失败回退
// "最佳视角"。微调后的相机由页面以 presetIndex=-1 临时生成,不缓存

export interface CameraDescriptionInput {
  camera: CameraPreset;
  presetIndex: number; // -1 = 自定义视角(微调后)
  furniture: { areaMm2: number; xMm: number; yMm: number; name?: string }[];
  roomPolygon: Point2D[];
  doorMidpoints?: Point2D[]; // 已归属当前房间的门洞中点(可空)
}

export interface CameraDescription {
  title: string;
  desc: string;
}

// 门洞归属:开口点集中点到房间任一边的最近距离 ≤ toleranceMm 时归属该房间。
// 开口点集由页面经 parse.toOpeningPoints(StructureSnapshot.openings)提供
export function filterRoomDoorMidpoints(
  openingPoints: Point2D[][],
  roomPolygon: Point2D[],
  toleranceMm = 300,
): Point2D[] {
  const result: Point2D[] = [];
  const segments: { a: Point2D; b: Point2D }[] = [];
  for (let i = 0; i < roomPolygon.length; i += 1) {
    segments.push({ a: roomPolygon[i], b: roomPolygon[(i + 1) % roomPolygon.length] });
  }
  for (const points of openingPoints) {
    if (points.length === 0) {
      continue;
    }
    const midpoint = {
      x: points.reduce((sum, p) => sum + p.x, 0) / points.length,
      y: points.reduce((sum, p) => sum + p.y, 0) / points.length,
    };
    const nearest = Math.min(
      ...segments.map((seg) => pointSegmentDistance(midpoint, seg.a, seg.b)),
    );
    if (nearest <= toleranceMm) {
      result.push(midpoint);
    }
  }
  return result;
}

function roomDiagonalMm(polygon: Point2D[]): number {
  let minX = Infinity;
  let minY = Infinity;
  let maxX = -Infinity;
  let maxY = -Infinity;
  for (const p of polygon) {
    minX = Math.min(minX, p.x);
    minY = Math.min(minY, p.y);
    maxX = Math.max(maxX, p.x);
    maxY = Math.max(maxY, p.y);
  }
  return Math.hypot(maxX - minX, maxY - minY);
}

// 主角:视线注视点 1.2m 内面积最大的命名家具;没有则房间内面积最大的命名家具
function heroFurnitureName(input: CameraDescriptionInput): string {
  const named = input.furniture.filter((item) => item.name);
  if (named.length === 0) {
    return "";
  }
  const near = named.filter(
    (item) =>
      Math.hypot(item.xMm - input.camera.targetXMm, item.yMm - input.camera.targetYMm)
      <= 1200,
  );
  const pool = near.length > 0 ? near : named;
  let best = pool[0];
  for (const item of pool) {
    if (item.areaMm2 > best.areaMm2) {
      best = item;
    }
  }
  return best.name ?? "";
}

// 预计包含:落在视野扇形内(方位角差 ≤ fov/2 且距离 ≤ 该方向裁剪半径)的命名家具,取前 3
function coveredFurnitureNames(input: CameraDescriptionInput): string[] {
  const eye = { x: input.camera.eyeXMm, y: input.camera.eyeYMm };
  const base = Math.atan2(
    input.camera.targetYMm - input.camera.eyeYMm,
    input.camera.targetXMm - input.camera.eyeXMm,
  );
  const halfFov = ((adaptiveFovDeg(input.camera) / 2) * Math.PI) / 180;
  const names: string[] = [];
  for (const item of input.furniture) {
    if (!item.name || names.includes(item.name)) {
      continue;
    }
    const angle = Math.atan2(item.yMm - eye.y, item.xMm - eye.x);
    let diff = Math.abs(angle - base) % (2 * Math.PI);
    if (diff > Math.PI) {
      diff = 2 * Math.PI - diff;
    }
    if (diff > halfFov) {
      continue;
    }
    const distance = Math.hypot(item.xMm - eye.x, item.yMm - eye.y);
    const clip = rayPolygonIntersection(eye, angle, input.roomPolygon);
    if (clip !== null && distance <= clip + 1) {
      names.push(item.name);
    }
    if (names.length >= 3) {
      break;
    }
  }
  return names;
}

export function describeCameraPreset(input: CameraDescriptionInput): CameraDescription {
  const hero = heroFurnitureName(input);
  const covered = coveredFurnitureNames(input);
  const label = input.presetIndex >= 0 ? "最佳视角" : "自定义视角";

  if (!hero) {
    return {
      title: input.presetIndex >= 0 ? label : `${label} · 当前构图`,
      desc: "预计呈现该空间整体布局",
    };
  }

  // "入户侧"前缀:存在归属当前房间的门洞且 eye 贴近(距离 < 房间对角线 1/4)时启用
  const eye = { x: input.camera.eyeXMm, y: input.camera.eyeYMm };
  const nearDoor = (input.doorMidpoints ?? []).some(
    (door) => Math.hypot(door.x - eye.x, door.y - eye.y) < roomDiagonalMm(input.roomPolygon) / 4,
  );
  const title = nearDoor
    ? `${label} · 从入户侧看向${hero}区`
    : `${label} · 主要朝向${hero}区`;
  return {
    title,
    desc: covered.length > 0 ? `预计包含${covered.join("、")}` : "预计呈现该空间整体布局",
  };
}
