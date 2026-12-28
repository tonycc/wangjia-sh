/**
 * 本地 4:3 横幅空间焦点机位推荐（原型演示版，对应 Step 2 下沉至 @tonycc/plan-editor 的算法）。
 * - 独立单功能房间：1 个黄金室内人眼视角（eyeHeight=1.35m, targetHeight=0.85m, 4:3 横幅 fovV≈54°）
 * - 客餐厅一体（living_dining）：显式拆出「看客厅」与「看餐厅」两个焦点视角
 */
import { regions, type Document } from "@tonycc/plan-editor";

export interface FocalCameraPreset {
  id: string;
  roomId: string;
  roomName: string;
  focalZone: "default" | "living" | "dining";
  label: string;
  /** Three.js 世界坐标（米）：x = planX/1000, y = 高度, z = -planY/1000 */
  eye: { x: number; y: number; z: number };
  target: { x: number; y: number; z: number };
  fovV: number;
}

const EYE_H = 1.35;
const TARGET_H = 0.88;
/** 4:3 横幅下 54° 垂直视场 ≈ 68.5° 水平视场，兼顾开阔度与低透视畸变。 */
const DEFAULT_FOV_V = 54;

const LIVING_CATS = new Set(["sofa", "coffee-table", "tv-cabinet", "side-table", "lounge-chair"]);
const DINING_CATS = new Set(["dining-set", "dining-table", "sideboard", "chair"]);
const SKIP_ROOM_TYPES = new Set(["window_recess", "enclosed_recess", "unknown"]);

function boundsOf(points: { x: number; y: number }[]) {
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

function pointInPolygon(x: number, y: number, ring: [number, number][]): boolean {
  let inside = false;
  for (let i = 0, j = ring.length - 1; i < ring.length; j = i++) {
    const [xi, yi] = ring[i];
    const [xj, yj] = ring[j];
    const hit = yi > y !== yj > y && x < ((xj - xi) * (y - yi)) / (yj - yi + 1e-9) + xi;
    if (hit) inside = !inside;
  }
  return inside;
}

function to3D(xMm: number, yMm: number, heightM: number) {
  return { x: xMm / 1000, y: heightM, z: -yMm / 1000 };
}

/** 在房间内选择一个远离注视点、留出墙距的舒适室内站位。 */
function pickEye(
  ring: [number, number][],
  targetX: number,
  targetY: number,
  preferDir?: { x: number; y: number },
): { x: number; y: number } {
  const b = boundsOf(ring.map(([x, y]) => ({ x, y })));
  const pad = Math.min(480, Math.min(b.maxX - b.minX, b.maxY - b.minY) * 0.18);
  const candidates: { x: number; y: number }[] = [];
  const steps = 6;
  for (let ix = 0; ix <= steps; ix++) {
    for (let iy = 0; iy <= steps; iy++) {
      const x = b.minX + pad + ((b.maxX - b.minX - 2 * pad) * ix) / steps;
      const y = b.minY + pad + ((b.maxY - b.minY - 2 * pad) * iy) / steps;
      if (pointInPolygon(x, y, ring)) candidates.push({ x, y });
    }
  }
  if (!candidates.length) return { x: b.cx, y: b.cy };

  let best = candidates[0];
  let bestScore = -Infinity;
  for (const pt of candidates) {
    const dist = Math.hypot(pt.x - targetX, pt.y - targetY);
    if (dist < 900) continue;
    // 理想拍摄距离 2.2m~4.6m
    let score = Math.min(dist, 4600) / 1000;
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

export function recommendFocalCameras(doc: Document): FocalCameraPreset[] {
  const presets: FocalCameraPreset[] = [];
  const regionList = regions(doc);
  const furnitureList = Object.values(doc.furniture);

  for (const region of regionList) {
    const room = doc.rooms[region.id] ?? region.room;
    const outer = region.polygon[0]?.[0];
    if (!room || SKIP_ROOM_TYPES.has(room.type) || !outer || outer.length < 3) continue;
    const ring: [number, number][] = outer.map(([x, y]) => [x, y]);
    const roomBounds = boundsOf(ring.map(([x, y]) => ({ x, y })));
    const areaM2 = ((roomBounds.maxX - roomBounds.minX) * (roomBounds.maxY - roomBounds.minY)) / 1_000_000;
    if (areaM2 < 2.2) continue;

    const inRoom = furnitureList.filter((item) => pointInPolygon(item.x, item.y, ring));

    if (room.type === "living_dining") {
      const livingItems = inRoom.filter((item) => LIVING_CATS.has(item.categoryId));
      const diningItems = inRoom.filter((item) => DINING_CATS.has(item.categoryId));

      // 焦点 1：看客厅
      const sofa = livingItems.find((item) => item.categoryId === "sofa");
      const livingTarget = livingItems.length
        ? boundsOf(livingItems.map((i) => ({ x: i.x, y: i.y })))
        : roomBounds;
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
        roomName: room.name || "客餐厅",
        focalZone: "living",
        label: `${room.name || "客餐厅"} · 看客厅`,
        eye: to3D(livingEye.x, livingEye.y, EYE_H),
        target: to3D(livingTarget.cx, livingTarget.cy, TARGET_H),
        fovV: DEFAULT_FOV_V,
      });

      // 焦点 2：看餐厅
      if (diningItems.length) {
        const diningTarget = boundsOf(diningItems.map((i) => ({ x: i.x, y: i.y })));
        const preferFromLiving = {
          x: livingTarget.cx - diningTarget.cx,
          y: livingTarget.cy - diningTarget.cy,
        };
        const diningEye = pickEye(ring, diningTarget.cx, diningTarget.cy, preferFromLiving);
        presets.push({
          id: `${region.id}:dining`,
          roomId: region.id,
          roomName: room.name || "客餐厅",
          focalZone: "dining",
          label: `${room.name || "客餐厅"} · 看餐厅`,
          eye: to3D(diningEye.x, diningEye.y, EYE_H),
          target: to3D(diningTarget.cx, diningTarget.cy, TARGET_H),
          fovV: DEFAULT_FOV_V,
        });
      }
      continue;
    }

    const primary = inRoom.find((item) => ["bed", "kids-bed", "sofa", "desk", "dining-table", "dining-set"].includes(item.categoryId));
    const targetPt = primary
      ? { cx: primary.x, cy: primary.y }
      : inRoom.length
        ? boundsOf(inRoom.map((i) => ({ x: i.x, y: i.y })))
        : roomBounds;
    const preferDir = primary
      ? {
          x: Math.cos(((primary.rotation + 90) * Math.PI) / 180),
          y: Math.sin(((primary.rotation + 90) * Math.PI) / 180),
        }
      : undefined;
    const eyePt = pickEye(ring, targetPt.cx, targetPt.cy, preferDir);
    presets.push({
      id: `${region.id}:default`,
      roomId: region.id,
      roomName: room.name || "空间",
      focalZone: "default",
      label: room.name || "空间",
      eye: to3D(eyePt.x, eyePt.y, EYE_H),
      target: to3D(targetPt.cx, targetPt.cy, TARGET_H),
      fovV: DEFAULT_FOV_V,
    });
  }

  return presets;
}
