import { isOpenShower, OPEN_SHOWER_NOTE } from "./shower";
// 紧凑卫浴以当前标准候选的剩余可用空间判定，不按面积缩小家具。
import type { Document, Furniture } from "./model";
import { regions, type Region } from "./projection";
import { contains } from "./geometry";
import { catalog, wallCandidates, openShowerCandidates } from "./layout-candidates";
import { placementChecker, doorZones } from "./layout-space";
import { passageTopology } from "./circulation-topology";
export const SHOWER_OMISSION_REASON = "紧凑卫浴未找到淋浴的标准位置，已省略淋浴";
// 生成与重载共用功能需求：独立洗衣房承担洗衣功能，普通阳台不重复要求。
// 只有普通阳台需要查看其他房间，其余房间不必重算整户分区（性能热点）。
export function roomTemplate(d:Document,r:Region,rs?:Region[]):string[]|undefined {
  const laundry=(name:string)=>["洗衣房","laundry","laundry_room"].includes(name.trim().toLowerCase());
  if(r.room.type==="balcony"&&!laundry(r.room.name)&&(rs??regions(d)).some(v=>!v.parentRoomId&&["balcony","unknown"].includes(v.room.type)&&laundry(v.room.name)))return [];
  if(r.room.type==="unknown"&&laundry(r.room.name))return catalog.templates.balcony;
  // 储物间、储藏室、杂物间、衣帽间等收纳空间默认留空，不再提示选择用途。
  if(r.room.type==="unknown"&&/储物|储藏|杂物|衣帽/.test(r.room.name))return [];
  return catalog.templates[r.room.type];
}
export function roomRequirements(d: Document, r: Region, items: Furniture[], accept?: (f: Furniture, others: Furniture[]) => boolean, rs?: Region[]) {
  const preferred = roomTemplate(d,r,rs) ?? [];
  const has = (category: string) => items.some(f => f.categoryId === category);
  let omitted: string[] = [];
  if (r.room.type === "bathroom" && has("toilet") && has("washbasin") && !has("shower")) {
    if (!accept) {
      const group = passageTopology(d, regions(d)).byRoom.get(r.id)!;
      const neighbors = Object.values(d.furniture).filter(f => contains(group.polygon, f) && !contains(r.polygon, f));
      const check = placementChecker(d, r, doorZones(d), group.polygon);
      accept = (f, others) => check(f, [...neighbors, ...others]);
    }
    // 用 accept 过滤候选，墙位全失败时会回退主区域自由点；先常规门区，再放宽生成池。
    const placeable = (limit: number, reserved = doorZones(d)) =>
      wallCandidates(d, r, "shower", limit, f => accept!(f, items), reserved);
    let candidates = placeable(40);
    if (!candidates.length) candidates = placeable(60);
    if (!candidates.length) candidates = placeable(60, []);
    // 仅当标准档（含较小淋浴）在重试后仍无合法点时才省略。
    if (!candidates.length && !openShowerCandidates(d,r,f=>accept!(f,items)).length) omitted = ["shower"];
  }
  const required = preferred.filter(c => !omitted.includes(c));
  return { preferred, required, omitted, missing: required.filter(c => !has(c)), reasons: [...(omitted.length ? [SHOWER_OMISSION_REASON] : []), ...(items.some(isOpenShower) ? [OPEN_SHOWER_NOTE] : [])] };
}
