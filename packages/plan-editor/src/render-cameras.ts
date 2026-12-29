/**
 * 本地 4:3 横幅室内焦点机位推荐。
 * - 独立单功能房间：1 个广角室内人眼视角（eyeHeight=1.35m, targetHeight=0.88m；标准房间 84° 水平视场 ≈ 68° 垂直视场，小/窄空间 88° ≈ 72°）
 * - 客餐厅一体（living_dining）：显式拆出「看客厅」与「看餐厅」两个焦点预设
 */
import type { Document, Furniture } from "./internal/model";
import { regions } from "./internal/projection";

export interface CameraVec3 {
  x: number;
  y: number;
  z: number;
}

export interface RoomCameraPreset {
  id: string;
  roomId: string;
  roomType: string;
  roomName: string;
  focalZone: "default" | "living" | "dining";
  label: string;
  /** Three.js 世界坐标（米）：x = planX / 1000, y = 高度, z = -planY / 1000 */
  eye: CameraVec3;
  target: CameraVec3;
  /** Three.js PerspectiveCamera 垂直视场角（度），4:3 下标准空间 68° ≈ 84° 水平视场，小/窄空间 72° ≈ 88° 水平视场。 */
  fovV: number;
  aspect: number;
}

const EYE_HEIGHT_M = 1.35;
const TARGET_HEIGHT_M = 0.88;
const STANDARD_HORIZONTAL_FOV_DEG = 84;
const COMPACT_HORIZONTAL_FOV_DEG = 88;
const COMPACT_ROOM_AREA_M2 = 6.5;
const COMPACT_ROOM_SPAN_MM = 2200;
const COMPACT_ROOM_TYPES = new Set(["balcony", "bathroom", "kitchen", "utility"]);
const MIN_ROOM_AREA_M2 = 2.2;

const LIVING_CATEGORIES = new Set(["sofa", "coffee-table", "tv-cabinet", "side-table", "lounge-chair", "wall-tv"]);
const DINING_CATEGORIES = new Set(["dining-set", "dining-table", "sideboard", "chair"]);
const SKIP_ROOM_TYPES = new Set(["window_recess", "enclosed_recess", "unknown"]);

function verticalFovForAspect(aspect: number, horizontalFovDeg = STANDARD_HORIZONTAL_FOV_DEG): number {
  const safeAspect = Number.isFinite(aspect) && aspect > 0.2 ? aspect : 4 / 3;
  const halfHRad = ((horizontalFovDeg / 2) * Math.PI) / 180;
  const vRad = 2 * Math.atan(Math.tan(halfHRad) / safeAspect);
  return Math.round((vRad * 180) / Math.PI);
}

function boundsOf(points: ReadonlyArray<{ x: number; y: number }>) {
  let minX = Infinity;
  let maxX = -Infinity;
  let minY = Infinity;
  let maxY = -Infinity;
  for (const p of points) {
    if (p.x < minX) minX = p.x;
    if (p.x > maxX) maxX = p.x;
    if (p.y < minY) minY = p.y;
    if (p.y > maxY) maxY = p.y;
  }
  return { minX, maxX, minY, maxY, cx: (minX + maxX) / 2, cy: (minY + maxY) / 2 };
}

function pointInPolygon(x: number, y: number, ring: ReadonlyArray<readonly [number, number]>): boolean {
  let inside = false;
  for (let i = 0, j = ring.length - 1; i < ring.length; j = i++) {
    const [xi, yi] = ring[i];
    const [xj, yj] = ring[j];
    const hit = yi > y !== yj > y && x < ((xj - xi) * (y - yi)) / (yj - yi + 1e-9) + xi;
    if (hit) inside = !inside;
  }
  return inside;
}

function to3D(xMm: number, yMm: number, heightM: number): CameraVec3 {
  return { x: xMm / 1000, y: heightM, z: -yMm / 1000 };
}

/** 在房间内选择一个远离注视点、尽量靠角退后的广角室内站位，兼顾近裁剪面安全距离。 */
function pickEye(
  ring: ReadonlyArray<readonly [number, number]>,
  targetX: number,
  targetY: number,
  preferDir?: { x: number; y: number },
): { x: number; y: number } {
  const b = boundsOf(ring.map(([x, y]) => ({ x, y })));
  const span = Math.min(b.maxX - b.minX, b.maxY - b.minY);
  const pad = Math.min(320, span * 0.35, Math.max(220, span * 0.14));
  const candidates: { x: number; y: number }[] = [];
  const steps = 6;
  for (let ix = 0; ix <= steps; ix++) {
    for (let iy = 0; iy <= steps; iy++) {
      const x = b.minX + pad + ((b.maxX - b.minX - 2 * pad) * ix) / steps;
      const y = b.minY + pad + ((b.maxY - b.minY - 2 * pad) * iy) / steps;
      if (pointInPolygon(x, y, ring)) candidates.push({ x, y });
    }
  }
  if (candidates.length === 0) return { x: b.cx, y: b.cy };

  const minDist = Math.min(900, Math.max(450, span * 0.45));
  let best = candidates[0];
  let bestScore = -Infinity;
  for (const pt of candidates) {
    const dist = Math.hypot(pt.x - targetX, pt.y - targetY);
    if (dist < minDist) continue;
    let score = Math.min(dist, 5500) / 1000;
    if (preferDir) {
      const len = Math.hypot(preferDir.x, preferDir.y) || 1;
      const vx = (pt.x - targetX) / dist;
      const vy = (pt.y - targetY) / dist;
      score += ((vx * preferDir.x + vy * preferDir.y) / len) * 2.2;
    }
    if (score > bestScore) {
      bestScore = score;
      best = pt;
    }
  }
  return best;
}

function focalPointFor(items: Furniture[], fallback: { cx: number; cy: number }) {
  if (items.length === 0) return fallback;
  return boundsOf(items.map((item) => ({ x: item.x, y: item.y })));
}

/**
 * 为户型文档中的房间生成 4:3 横幅本地推荐焦点机位。
 * @param document 户型文档
 * @param roomId 可选，只返回指定房间的机位预设
 * @param aspect 画幅宽高比，默认 4 / 3
 */
export function recommendRoomCameras(
  document: Document,
  roomId?: string,
  aspect = 4 / 3,
): RoomCameraPreset[] {
  const presets: RoomCameraPreset[] = [];
  const regionList = regions(document);
  const furnitureList = Object.values(document.furniture);
  const standardFovV = verticalFovForAspect(aspect, STANDARD_HORIZONTAL_FOV_DEG);
  const compactFovV = verticalFovForAspect(aspect, COMPACT_HORIZONTAL_FOV_DEG);

  for (const region of regionList) {
    if (roomId && region.id !== roomId) continue;
    const room = document.rooms[region.id] ?? region.room;
    const outer = region.polygon[0]?.[0];
    if (!room || SKIP_ROOM_TYPES.has(room.type) || !outer || outer.length < 3) continue;
    const ring: [number, number][] = outer.map(([x, y]) => [x, y]);
    const roomBounds = boundsOf(ring.map(([x, y]) => ({ x, y })));
    const widthMm = roomBounds.maxX - roomBounds.minX;
    const depthMm = roomBounds.maxY - roomBounds.minY;
    const areaM2 = (widthMm * depthMm) / 1_000_000;
    if (areaM2 < MIN_ROOM_AREA_M2) continue;

    const isCompact =
      COMPACT_ROOM_TYPES.has(room.type) ||
      areaM2 < COMPACT_ROOM_AREA_M2 ||
      Math.min(widthMm, depthMm) < COMPACT_ROOM_SPAN_MM;
    const fovV = isCompact ? compactFovV : standardFovV;

    const inRoom = furnitureList.filter((item) => pointInPolygon(item.x, item.y, ring));
    const roomName = room.name || room.type;

    if (room.type === "living_dining") {
      const livingItems = inRoom.filter((item) => LIVING_CATEGORIES.has(item.categoryId));
      const diningItems = inRoom.filter((item) => DINING_CATEGORIES.has(item.categoryId));

      const sofa = livingItems.find((item) => item.categoryId === "sofa");
      const livingTarget = focalPointFor(livingItems, roomBounds);
      const sofaFront = sofa
        ? {
            x: Math.cos(((sofa.rotation + 90) * Math.PI) / 180),
            y: Math.sin(((sofa.rotation + 90) * Math.PI) / 180),
          }
        : undefined;
      const livingEye = pickEye(ring, livingTarget.cx, livingTarget.cy, sofaFront);
      presets.push({
        id: `${region.id}:living`,
        roomId: region.id,
        roomType: room.type,
        roomName,
        focalZone: "living",
        label: `${roomName} · 看客厅`,
        eye: to3D(livingEye.x, livingEye.y, EYE_HEIGHT_M),
        target: to3D(livingTarget.cx, livingTarget.cy, TARGET_HEIGHT_M),
        fovV,
        aspect,
      });

      const diningTarget = focalPointFor(diningItems, {
        cx: roomBounds.cx + (roomBounds.cx - livingTarget.cx) * 0.4,
        cy: roomBounds.cy + (roomBounds.cy - livingTarget.cy) * 0.4,
      });
      const preferFromLiving = {
        x: livingTarget.cx - diningTarget.cx,
        y: livingTarget.cy - diningTarget.cy,
      };
      const diningEye = pickEye(ring, diningTarget.cx, diningTarget.cy, preferFromLiving);
      presets.push({
        id: `${region.id}:dining`,
        roomId: region.id,
        roomType: room.type,
        roomName,
        focalZone: "dining",
        label: `${roomName} · 看餐厅`,
        eye: to3D(diningEye.x, diningEye.y, EYE_HEIGHT_M),
        target: to3D(diningTarget.cx, diningTarget.cy, TARGET_HEIGHT_M),
        fovV,
        aspect,
      });
      continue;
    }

    const hero = inRoom.find((item) =>
      ["bed", "kids-bed", "sofa", "desk", "kitchen-cabinet", "kitchen-island", "vanity", "bathtub"].includes(
        item.categoryId,
      ),
    );
    const focal = hero ? { cx: hero.x, cy: hero.y } : focalPointFor(inRoom, roomBounds);
    // 兼顾焦点家具与房间中心，避免小/窄空间只盯着单件设备而截断全局。
    const target = {
      cx: (focal.cx + roomBounds.cx) / 2,
      cy: (focal.cy + roomBounds.cy) / 2,
    };
    const heroFront = hero
      ? {
          x: Math.cos(((hero.rotation + 90) * Math.PI) / 180),
          y: Math.sin(((hero.rotation + 90) * Math.PI) / 180),
        }
      : undefined;
    const eye = pickEye(ring, target.cx, target.cy, heroFront);
    presets.push({
      id: `${region.id}:default`,
      roomId: region.id,
      roomType: room.type,
      roomName,
      focalZone: "default",
      label: roomName,
      eye: to3D(eye.x, eye.y, EYE_HEIGHT_M),
      target: to3D(target.cx, target.cy, TARGET_HEIGHT_M),
      fovV,
      aspect,
    });
  }

  return presets;
}
