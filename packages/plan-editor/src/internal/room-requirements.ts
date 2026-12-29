import { isOpenShower, OPEN_SHOWER_NOTE } from "./shower";
// 紧凑卫浴以当前标准候选的剩余可用空间判定，不按面积缩小家具。
import type { Document, Furniture } from "./model";
import { regions, type Region } from "./projection";
import { add, area, contains, lerp, mul, normal, sub, unit } from "./geometry";
import { catalog, wallCandidates, openShowerCandidates } from "./layout-candidates";
import { placementChecker, doorZones } from "./layout-space";
import { passageTopology } from "./circulation-topology";
export const SHOWER_OMISSION_REASON = "紧凑卫浴未找到淋浴的标准位置，已省略淋浴";

// 识别干湿分离卫生间对：外侧紧凑干区（< 2.5 m²，连通外部空间）仅摆洗手台，
// 内侧湿区（仅经由该干区进入）摆马桶 + 淋浴，不再重复塞第二个洗手台。
function dryWetBathroomRole(d: Document, r: Region, list: Region[]): "dry" | "wet" | null {
  if (r.room.type !== "bathroom" || r.parentRoomId) return null;
  const bathrooms = list.filter(v => !v.parentRoomId && v.room.type === "bathroom");
  if (bathrooms.length < 2) return null;
  const active = list.filter(v => !v.parentRoomId);
  const neighbors = new Map<string, Set<string>>(active.map(v => [v.id, new Set()]));
  const linkAt = (mid: { x: number; y: number }, n: { x: number; y: number }, step: number) => {
    const a = active.find(v => contains(v.polygon, add(mid, mul(n, step))));
    const b = active.find(v => contains(v.polygon, add(mid, mul(n, -step))));
    if (a && b && a.id !== b.id) { neighbors.get(a.id)!.add(b.id); neighbors.get(b.id)!.add(a.id); }
  };
  for (const o of Object.values(d.openings)) {
    if (o.kind === "window") continue;
    const w = d.walls[o.wallId];
    if (!w || w.structure === "virtual") continue;
    const a = d.nodes[w.a], u = unit(sub(d.nodes[w.b], a));
    linkAt(add(a, mul(u, o.offset)), normal(u), w.thickness / 2 + 40);
  }
  for (const w of Object.values(d.walls)) {
    if (w.structure !== "virtual") continue;
    const a = d.nodes[w.a], b = d.nodes[w.b], n = normal(unit(sub(b, a)));
    for (const t of [.25, .5, .75]) linkAt(lerp(a, b, t), n, 40);
  }
  const byId = new Map(active.map(v => [v.id, v]));
  const isDryWetPair = (dry: Region, wet: Region) => {
    if (dry.id === wet.id || area(dry.polygon) >= 2.5e6) return false;
    const wetAdj = [...(neighbors.get(wet.id) ?? [])];
    if (wetAdj.length !== 1 || wetAdj[0] !== dry.id) return false;
    const dryAdj = [...(neighbors.get(dry.id) ?? [])];
    return dryAdj.some(id => byId.get(id)?.room.type !== "bathroom");
  };
  for (const other of bathrooms) {
    if (isDryWetPair(other, r)) return "wet";
    if (isDryWetPair(r, other)) return "dry";
  }
  return null;
}

// 生成与重载共用功能需求：独立洗衣房承担洗衣功能，普通阳台不重复要求；干湿分离卫浴按干/湿区拆分配置。
// 只有普通阳台和卫浴需要查看其他房间，其余房间不必重算整户分区（性能热点）。
export function roomTemplate(d:Document,r:Region,rs?:Region[]):string[]|undefined {
  const laundry=(name:string)=>["洗衣房","laundry","laundry_room"].includes(name.trim().toLowerCase());
  if(r.room.type==="balcony"&&!laundry(r.room.name)&&(rs??regions(d)).some(v=>!v.parentRoomId&&["balcony","unknown"].includes(v.room.type)&&laundry(v.room.name)))return [];
  if(r.room.type==="unknown"&&laundry(r.room.name))return catalog.templates.balcony;
  // 储物间、储藏室、杂物间、衣帽间等收纳空间默认留空，不再提示选择用途。
  if(r.room.type==="unknown"&&/储物|储藏|杂物|衣帽/.test(r.room.name))return [];
  if(r.room.type==="bathroom"){
    const role = dryWetBathroomRole(d, r, rs ?? regions(d));
    if (role === "dry") return ["washbasin"];
    if (role === "wet") return ["toilet", "shower"];
  }
  return catalog.templates[r.room.type];
}
export function roomRequirements(d: Document, r: Region, items: Furniture[], accept?: (f: Furniture, others: Furniture[]) => boolean, rs?: Region[]) {
  const preferred = roomTemplate(d,r,rs) ?? [];
  const has = (category: string) => items.some(f => f.categoryId === category);
  let omitted: string[] = [];
  if (r.room.type === "bathroom" && preferred.includes("shower") && has("toilet") && (!preferred.includes("washbasin") || has("washbasin")) && !has("shower")) {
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
