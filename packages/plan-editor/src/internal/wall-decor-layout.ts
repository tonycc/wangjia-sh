// 地面家具全部就位后追加墙饰：以靠墙家具为锚点居中悬挂，不参与地面布局的搜索与评级。
import { contains } from "./geometry";
import { catalog, furniture } from "./layout-candidates";
import type { Document, Furniture } from "./model";
import type { Region } from "./projection";
import { defaultElevation, mountBehind, wallFaces, wallMountIssues } from "./wall-mount";

interface DecorRule { anchors: string[]; categoryId: string; width: (anchor: Furniture) => number }
const art = (anchor: string): DecorRule => ({ anchors: [anchor], categoryId: "wall-art", width: f => Math.min(f.width * 0.6, 1200) });
const RULES: Record<string, DecorRule> = {
  living: art("sofa"),
  living_dining: art("sofa"),
  bedroom: art("bed"),
  bathroom: { anchors: ["washbasin", "vanity"], categoryId: "wall-mirror", width: f => Math.min(f.width, 800) },
};

/** 直接写入 document；existing 为布局前已有的家具，房间内原有任何家具（含墙饰）时不生成。 */
export function addWallDecor(document: Document, rooms: Region[], existing: Furniture[], only?: string): void {
  const targets = rooms.filter(r => !r.parentRoomId && RULES[r.room.type] && (!only || r.id === only)
    && !existing.some(f => contains(r.polygon, f)));
  if (!targets.length) return;
  const faces = wallFaces(document, targets);
  for (const r of targets) {
    const rule = RULES[r.room.type];
    const anchor = Object.values(document.furniture).find(f => rule.anchors.includes(f.categoryId) && contains(r.polygon, f));
    if (!anchor) continue;
    const [, depth, height] = catalog.categories[rule.categoryId].sizes[0], width = Math.round(rule.width(anchor));
    const pose = mountBehind(faces.filter(face => face.roomId === r.id), anchor, { width, depth });
    if (!pose) continue;
    const item: Furniture = { ...furniture(rule.categoryId, [width, depth, height], pose.x, pose.y, pose.rotation), elevation: defaultElevation(rule.categoryId) };
    let id = `auto-${r.id}-${rule.categoryId}`;
    while (document.furniture[id]) id += "-new";
    document.furniture[id] = item;
    // 与门窗、低梁冲突或超出墙面时放弃，不挪位。
    if (wallMountIssues(document, faces).some(issue => issue.furnitureId === id)) delete document.furniture[id];
  }
}
