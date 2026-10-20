import { clone, type Document, type PlanLayoutSeed } from "./model";
import { defaultLayout } from "./layout";
import { regions } from "./projection";
import { contains } from "./geometry";

// 只放入中心落在目标房间多边形内的种子。defaultLayout 见到房间里已有家具就整间保持不动。
export function placeSeed(document: Document, seed: PlanLayoutSeed | null, only?: string): Document {
  const items = seed ? Object.entries(seed.furniture) : [];
  if (!items.length) return document;
  const next = clone(document);
  const rooms = regions(next).filter(room => !only || room.id === only);
  for (const [id, item] of items) {
    if (next.furniture[id] || !rooms.some(room => contains(room.polygon, item))) continue;
    next.furniture[id] = clone(item);
  }
  return next;
}

export function composePlanLayout(document: Document, seed: PlanLayoutSeed | null, options: { only?: string } = {}) {
  return defaultLayout(placeSeed(document, seed, options.only), options);
}
