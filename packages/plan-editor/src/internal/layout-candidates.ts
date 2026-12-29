import { OPEN_SHOWER_PRESET } from "./shower";
import type { Document, Furniture } from "./model";
import type { Region } from "./projection";
import data from "./catalog";
import { kitchenWallDocument } from "./kitchen-wall-runs";
import { diningSeats } from "./dining";
import { add, sub, mul, unit, normal, distance, contains, dot, lerp, box, bounds, intersection, area, difference, type MultiPolygon, outsideArea, overlapArea } from "./geometry";
import { entrances, footprint, local, mainRegions, doorZones, type MainRegion } from "./layout-space";
export const catalog = data as { version: string; categories: Record<string, { label: string; sizes: number[][]; symbol: string; mounting?: "wall"; elevation?: number }>; styles: Record<string, { categoryId: string; label: string; group: string; size: number[] }>; templates: Record<string, string[]> };
export function reducedFurniture(f:Furniture):boolean {
  // 橱柜宽度是拼接模数，600 mm 模块与转角柜不是整组规格减配。
  if(f.origin!=="auto"||f.categoryId==="kitchen-cabinet")return false;
  if(f.categoryId==="dining-set")return diningSeats(f)<4;
  return (catalog.categories[f.categoryId]?.sizes.findIndex(s=>s[0]===f.width&&s[1]===f.depth)??-1)>0;
}
export interface Candidate { item: Furniture; score: number; wallId?: string; tier: number }
export function furniture(categoryId: string, size: number[], x: number, y: number, rotation: number): Furniture {
  return { categoryId, presetId: `${categoryId}-1`, x, y, rotation: ((rotation % 360) + 360) % 360,
    width: size[0], depth: size[1], height: size[2], origin: "auto", locked: false };
}
export interface WallSpan { wallId: string; start: number; end: number; side: number }
const spanCache = new WeakMap<Document, WeakMap<Region, WallSpan[]>>();
const mergedWallCache = new WeakMap<Document, Document | null>();
function mergedWallDocument(d: Document): Document | null {
  let runs = mergedWallCache.get(d);
  if (runs === undefined) {
    const merged = kitchenWallDocument(d);
    runs = Object.keys(merged.walls).length < Object.keys(d.walls).length ? merged : null;
    mergedWallCache.set(d, runs);
  }
  return runs;
}
export function roomWallSpans(d: Document, r: Region): WallSpan[] {
  let byRegion = spanCache.get(d);
  if (!byRegion) { byRegion = new WeakMap(); spanCache.set(d, byRegion); }
  const cached = byRegion.get(r); if (cached) return cached;
  const spans: WallSpan[] = [];
  for (const [wallId, w] of Object.entries(d.walls)) {
    if (w.structure === "virtual") continue;
    const a = d.nodes[w.a], b = d.nodes[w.b], len = distance(a, b), u = unit(sub(b, a)), n = normal(u);
    if (len < 300) continue;
    for (const side of [1, -1]) {
      // 只取该房间实际接触的内墙面；长墙可能跨多个房间，柱垛也会把墙面截断。
      const center = add(lerp(a, b, .5), mul(n, side * (w.thickness / 2 + 2)));
      const strip = box(center.x, center.y, len, 2, Math.atan2(u.y, u.x) * 180 / Math.PI);
      for (const rings of intersection(strip, r.polygon)) {
        const offsets = rings[0].map(([x, y]) => dot(sub({ x, y }, a), u));
        const start = Math.max(0, Math.min(...offsets)) + 10, end = Math.min(len, Math.max(...offsets)) - 10;
        if (end - start >= 300) spans.push({ wallId, start, end, side });
      }
    }
  }
  byRegion.set(r, spans); return spans;
}
export function wallCandidates(d: Document, r: Region, category: string, limit = 40, valid?: (f: Furniture) => boolean, reserved: MultiPolygon[] = doorZones(d), maxTier = Infinity): Candidate[] {
  // 长墙可以跨越多个房间；始终按本房间实际内墙面取点，不能因一个位置可用就跳过其余墙段。
  const sizes=catalog.categories[category].sizes.slice(0,maxTier+1);
  let precise=collectCandidates(d,r,category,limit,sizes,roomWallSpans(d,r));
  // 电视柜支持跨越被丁字墙拆开的共线实墙段，最终放置仍严格校验原始房间边界与障碍。
  if(category==="tv-cabinet"){
    const runs=mergedWallDocument(d);
    if(runs){
      const extra=collectCandidates(runs,r,category,limit,sizes,roomWallSpans(runs,r));
      const merged=[...precise,...extra.filter(c=>!precise.some(p=>p.item.width===c.item.width&&p.item.depth===c.item.depth&&p.item.rotation===c.item.rotation&&distance(p.item,c.item)<200))];
      precise=sizes.flatMap((_,tier)=>merged.filter(c=>c.tier===tier).sort((a,b)=>b.score-a.score).slice(0,Math.floor(limit/sizes.length)))
        .sort((a,b)=>a.tier-b.tier||b.score-a.score);
    }
  }
  if(precise.some(c=>valid ? valid(c.item) : outsideArea(box(c.item.x,c.item.y,c.item.width,c.item.depth,c.item.rotation),r.polygon)<=1))return precise;
  // 没有可用实墙时按主区域试独立摆放；中心点之外保留边缘位置，给使用面留空间。
  const free: Candidate[] = [], parts = mainRegions(d, r, reserved);
  for (const [tier, size] of sizes.entries()) for (const part of parts) for (const turn of [0, 90, 180, 270]) {
    const width = turn % 180 ? part.depth : part.width, depth = turn % 180 ? part.width : part.depth;
    if (size[0] > width || size[1] > depth) continue;
    const pose = furniture(category, size, part.center.x, part.center.y, part.rotation + turn);
    for (const x of [0, -1, 1]) for (const y of [0, -1, 1]) {
      const dx = x * Math.max(0, (width - size[0]) / 2 - 10), dy = y * Math.max(0, (depth - size[1]) / 2 - 10);
      const radians = pose.rotation * Math.PI / 180;
      const item = { ...pose, x: pose.x + dx * Math.cos(radians) - dy * Math.sin(radians), y: pose.y + dx * Math.sin(radians) + dy * Math.cos(radians) };
      if (free.some(c => c.tier === tier && c.item.rotation === item.rotation && distance(c.item, item) < 1)) continue;
      free.push({ item, tier, score: -10 - tier - Math.hypot(dx, dy) / 10000 });
    }
  }
  // 使用空间、门区和结构检查仍共享房间配额；非法点不能占满候选名额。
  return free.filter(c => valid ? valid(c.item) : true).slice(0, limit);
}
// 紧凑卧室可让双人床的长边贴墙；床头墙不足整床宽时不能直接退成单人床。
// 复用真实内墙段和门窗避让，以床长作为沿墙跨度，再转换回床自身坐标。
export function sideBedCandidates(d: Document, r: Region, valid: (f: Furniture) => boolean): Candidate[] {
  const sizes = catalog.categories.bed.sizes.filter(s => s[0] >= 1500);
  const spans = collectCandidates(d, r, "bed", 32, sizes.map(s => [s[1], s[0], s[2]]), roomWallSpans(d, r));
  const result: Candidate[] = [];
  for (const c of spans) for (const turn of [-90, 90]) {
    const item = furniture("bed", sizes[c.tier], c.item.x, c.item.y, c.item.rotation + turn);
    if (!valid(item)) continue;
    // 同一侧墙位置优先床头接近房间边界的朝向，避免床头无谓地朝向房间中央。
    const head = local(item, 0, -item.depth / 2 - 25);
    // 连续分值保留通用布尔运算：快速路径的浮点噪声会改变同分候选的先后。
    const support = area(difference(box(head.x, head.y, item.width, 50, item.rotation), r.polygon)) / (item.width * 50);
    // 床头必须靠墙：床头外侧 50 mm 条带至少 60% 落在房间外（墙体）。允许床头一端越过墙端或转角，
    // 但不能顶着衣柜侧板或悬在房间中部（条带全在房内时为 0）。
    if (support < .6) continue;
    result.push({ ...c, item, score: c.score + support, wallId: `${c.wallId}:side` });
  }
  return result.sort((a,b) => a.tier-b.tier || b.score-a.score).slice(0,32);
}
// 由电视柜的可用墙段反推沙发的对向位置，补足两面墙开口错位时的对齐候选。
export function sofaCandidates(d:Document,r:Region,valid:(f:Furniture,others:Furniture[])=>boolean, reserved: MultiPolygon[] = doorZones(d)):Candidate[]{
  const original=wallCandidates(d,r,"sofa",60,undefined,reserved),paired:Candidate[]=[];
  const checked=original.filter(c=>valid(c.item,[])).map(c=>({candidate:c,paired:oppositeTV(d,c.item,r.room.floorElevation ?? 0,r).some(tv=>valid(tv.item,[c.item]))}));
  // 始终补充由电视柜位置反推的对位沙发（每档最多 8 个）：门窗让正对位置不可用时，沙发可在四分之一宽的中轴容差内微移避让。
  const pairedCounts=catalog.categories.sofa.sizes.map(()=>0);
  const spans=roomWallSpans(d,r),tvs=wallCandidates(d,r,"tv-cabinet",40,undefined,reserved);
  for(const [tier,size] of catalog.categories.sofa.sizes.entries())for(const tv of tvs)for(const span of spans){
    if(pairedCounts[tier]>=8)continue;
    const w=d.walls[span.wallId],a=d.nodes[w.a],u=unit(sub(d.nodes[w.b],a)),n=mul(normal(u),span.side);
    const facing=normal({x:Math.cos(tv.item.rotation*Math.PI/180),y:Math.sin(tv.item.rotation*Math.PI/180)});
    if(dot(n,facing)>-.998)continue;
    const target=dot(sub(tv.item,a),u),reach=size[0]/4;
    const lo=Math.max(span.start+size[0]/2,target-reach),hi=Math.min(span.end-size[0]/2,target+reach);
    if(lo>hi)continue;
    let free = [[lo, hi]];
    for(const o of Object.values(d.openings).filter(o=>o.wallId===span.wallId&&(o.kind!=="window"||size[2]>w.bottom+o.sill-(r.room.floorElevation??0)))){
      const left=o.offset-(o.width+size[0])/2-10,right=o.offset+(o.width+size[0])/2+10;
      free=free.flatMap(([s,e])=>right<=s||left>=e?[[s,e]]:[[s,Math.min(e,left)],[Math.max(s,right),e]].filter(([x,y])=>x<=y));
    }
    if(!free.length)continue;
    const offset=free.map(([s,e])=>Math.max(s,Math.min(e,target))).sort((x,y)=>Math.abs(x-target)-Math.abs(y-target))[0];
    const p=add(add(a,mul(u,offset)),mul(n,w.thickness/2+size[1]/2+10));
    const item=furniture("sofa",size,p.x,p.y,Math.atan2(u.y,u.x)*180/Math.PI+(span.side<0?180:0));
    if(!contains(r.polygon,item)||dot(sub(tv.item,item),n)<size[1]/2+1600)continue;
    if([...original,...paired].some(c=>c.item.rotation===item.rotation&&c.tier===tier&&distance(c.item,item)<1))continue;
    paired.push({item,tier,wallId:span.wallId,score:tv.score-Math.abs(offset-target)/1000});pairedCounts[tier]++;
  }
  // 硬检查先于 60 个锚点名额；完整对向关系先于没有电视柜的位置。
  const ranked=[...checked,...paired.filter(c=>valid(c.item,[])).map(c=>({candidate:c,paired:oppositeTV(d,c.item,r.room.floorElevation ?? 0,r).some(tv=>valid(tv.item,[c.item]))}))];
  ranked.sort((a,b)=>Number(b.paired)-Number(a.paired)||a.candidate.tier-b.candidate.tier||b.candidate.score-a.candidate.score);
  const selected:Candidate[]=[],families=new Set<string>();
  for(const {candidate:c} of ranked){const key=`${Math.round(c.item.rotation/5)%72}:${c.tier}`;if(!families.has(key)){families.add(key);selected.push(c);}}
  for(const {candidate:c} of ranked)if(!selected.includes(c))selected.push(c);
  return selected.slice(0,60);
}
// 连续台面按整条柜体链的占地选择墙面，逐模块仍使用相同的精确放置检查。
export function wallRunCandidates(d: Document, r: Region, sizes: number[][]): Candidate[] {
  const original = collectCandidates(d, r, "kitchen-cabinet", 60, sizes, roomWallSpans(d, r));
  if (original.length) return original;
  // 单段墙放不下整条柜体时，再按连续支撑墙计算；精确放置仍检查原始地面与门区。
  const runs = kitchenWallDocument(d);
  return collectCandidates(runs, r, "kitchen-cabinet", 60, sizes, roomWallSpans(runs, r));
}
function collectCandidates(d: Document, r: Region, category: string, limit: number, sizes: number[][], roomSpans?: WallSpan[]): Candidate[] {
  const result: Candidate[] = [], doors = entrances(d, r);
  for (const [tier, size] of sizes.entries()) {
    const [width, depth, height] = size;
    for (const [wallId, w] of Object.entries(d.walls)) {
      if (w.structure === "virtual") continue;
      const a = d.nodes[w.a], b = d.nodes[w.b], len = distance(a, b), u = unit(sub(b, a)), n = normal(u);
      if (len < width + 20) continue;
      const openings = Object.values(d.openings).filter(o => o.wallId === wallId);
      // 第 4、5 项保留本房间完整墙段，门洞拆分后仍按房间墙段计算长度与居中。
      let spans = roomSpans ? roomSpans.filter(s => s.wallId === wallId).map(s => [s.start, s.end, s.side, s.start, s.end])
        : [[w.thickness / 2 + 10, len - w.thickness / 2 - 10, 0, w.thickness / 2 + 10, len - w.thickness / 2 - 10]];
      for (const o of openings.filter(o => o.kind !== "window" || height > w.bottom + o.sill - (r.room.floorElevation ?? 0))) {
        const lo = o.offset - o.width / 2 - 10, hi = o.offset + o.width / 2 + 10;
        spans = spans.flatMap(([start, end, side, from, to]) => hi <= start || lo >= end ? [[start, end, side, from, to]] : [[start, Math.max(start, lo), side, from, to], [Math.min(end, hi), end, side, from, to]]);
      }
      for (const [start, end, roomSide, from, to] of spans.filter(([a, b]) => b - a >= Math.max(300, width))) {
        const center = (from + to) / 2, spanLength = Math.max(1, to - from);
        const loPos = start + width / 2, hiPos = end - width / 2;
        const positions = [(start + end) / 2, loPos, hiPos];
        const pushUnique = (t: number, tol = 50) => {
          if (t >= loPos - .5 && t <= hiPos + .5 && !positions.some(v => Math.abs(v - t) < tol)) positions.push(t);
        };
        // 本房间墙段正中（未被门洞截断时）也是候选，床、电视柜等居中件不必依赖拆分后的片段中点。
        if (center >= loPos - .5 && center <= hiPos + .5 && !positions.some(t => Math.abs(t - center) < 1)) positions.unshift(center);
        // 床靠边时也应留出上下床空间；保留原位置，补充按使用侧净空内移的位置。
        if(["bed","kids-bed"].includes(category)) {
          const left=width<=1000?0:600,right=600;
          if(end-start>=width+left+right)positions.push(loPos+600,hiPos-600);
        }
        // 紧邻侧墙开窗（300 mm 侧向挡窗带）或侧墙宽门接近区（约 900 mm）时，补充退让后的贴边锚点；
        // 长连续墙（如竖厅客餐厅）再按固定步距细分，避免只在整墙正中与两端取点。
        if (["sofa", "bed", "kids-bed"].includes(category)) { pushUnique(loPos + 320); pushUnique(hiPos - 320); }
        if (category === "sofa") { pushUnique(loPos + 920); pushUnique(hiPos - 920); }
        if (["sofa", "tv-cabinet", "sideboard"].includes(category) && hiPos - loPos >= 1600) {
          const steps = Math.min(4, Math.ceil((hiPos - loPos) / 1600));
          for (let i = 1; i < steps; i++) pushUnique(loPos + (hiPos - loPos) * i / steps);
        }
        // 书桌可放在窗下：低于窗台时补「与窗居中」和「与窗边对齐」的位置，采光面朝向使用者。
        const lowWindows = category === "desk" ? openings.filter(o => o.kind === "window" && height <= w.bottom + o.sill - (r.room.floorElevation ?? 0)) : [];
        for (const o of lowWindows) for (const t of [o.offset, o.offset - (o.width - width) / 2, o.offset + (o.width - width) / 2])
          if (t - width / 2 >= start - .5 && t + width / 2 <= end + .5 && !positions.some(v => Math.abs(v - t) < 1)) positions.push(t);
        for (const t of positions) for (const side of roomSide ? [roomSide] : [1, -1]) {
          const p = add(add(a, mul(u, t)), mul(n, side * (w.thickness / 2 + depth / 2 + 10)));
          if (!contains(r.polygon, p)) continue;
          const away = doors.length ? Math.min(...doors.map(q => distance(p, q))) : 0;
          const window = openings.some(o => o.kind === "window" && Math.abs(o.offset - t) < (o.width + width) / 2);
          // 窗下居中优先于贴窗边；其余挡窗位置仍扣分。
          const underWindow = lowWindows.some(o => Math.abs(o.offset - t) <= Math.max(0, (o.width - width) / 2) + .5);
          const centered = lowWindows.some(o => Math.abs(o.offset - t) < 1);
          const score = away / 1000 + spanLength / 4000 - Math.abs(t - center) / spanLength - tier * .25
            + (centered ? .75 : underWindow ? .5 : window ? -1 : 0);
          result.push({ item: furniture(category, size, p.x, p.y, Math.atan2(u.y, u.x) * 180 / Math.PI + (side < 0 ? 180 : 0)), score, wallId, tier });
        }
      }
    }
  }
  // 每档保留候选，避免大尺寸占满配额后根本没有尝试标准小档。
  const unique = result.filter((c, i) => !result.slice(0, i).some(p => p.item.width === c.item.width && p.item.depth === c.item.depth
    && p.item.rotation === c.item.rotation && distance(p.item, c.item) < 1));
  return sizes.flatMap((_, tier) => unique.filter(c => c.tier === tier)
    .sort((a, b) => b.score - a.score).slice(0, Math.floor(limit / sizes.length)))
    .sort((a, b) => a.tier - b.tier || b.score - a.score);
}
// 开放湿区没有高围挡，可以邻窗；优先避开门洞禁区并保持大规格档次，仅在无非挡门位置时回退与门区共用地面。
export function openShowerCandidates(d:Document,r:Region,valid:(f:Furniture)=>boolean):Furniture[]{
  const zones = doorZones(d);
  return collectCandidates(d,r,"shower",24,catalog.categories.shower.sizes.map(s=>[s[0],s[1],0]),roomWallSpans(d,r))
    .map(c=>({ item: {...c.item,height:2100,presetId:OPEN_SHOWER_PRESET}, tier: c.tier, score: c.score }))
    .filter(c=>valid(c.item))
    .map(c=>({ ...c, blocksDoor: Number(zones.some(z => overlapArea(footprint(c.item), z) > 1)) }))
    .sort((a,b)=>a.blocksDoor-b.blocksDoor||a.tier-b.tier||b.score-a.score)
    .map(c=>c.item);
}
export function diningCandidates(d: Document, rs: Region[], r: Region, main: MainRegion[], valid:(item:Furniture)=>boolean = ()=>true, limit = 6, sizeIndex = 0): Candidate[] {
  const kitchen = rs.find(v => v.room.type === "kitchen"), candidates: (Candidate & { clearance:number })[] = [];
  // 默认四座；四座全部放不下时才由布局回退到双座（减配档）。
  const size = catalog.categories["dining-set"].sizes[sizeIndex], tier = sizeIndex > 0 ? 1 : 0;
  const kitchenScore = (p: { x: number; y: number }) => kitchen ? -distance(p, kitchen.room.anchor) / 1000 : 0;
  // 默认布局要求四座核心容量；双座、六座保留为目录及已有实例的表达规格。
  for (const m of main) {
    const pose = furniture("dining-set", size, m.center.x, m.center.y, m.rotation);
    // 家具本体须落在主区域，使用空间可与门前或通行区共享，最后统一检查真实房间。
    // 优先按 550 mm 采样以兼容 500 mm 人员可达直径及 100 mm 网格量化，紧凑空间再回退 350 mm 与贴边。
    for (const turn of [0, 90]) for (const clearance of [550, 350, 0]) {
      const along = turn ? m.depth : m.width, across = turn ? m.width : m.depth;
      if (along < pose.width || across < pose.depth + clearance * 2) continue;
      const offsets = [-1, 1, 0].map(side => side * Math.max(0, (along - pose.width) / 2 - 450));
      // 餐桌无椅短边在靠厨房一侧补充贴墙 10 mm 锚点，便于紧贴厨房实墙缩进凹位而不挤占原有退墙解。
      const maxAlong = Math.max(0, (along - pose.width) / 2 - 10);
      if (kitchen && maxAlong > Math.abs(offsets[0]) + 50) {
        const f = { ...pose, rotation: pose.rotation + turn };
        const flush = kitchenScore(local(f, maxAlong, 0)) >= kitchenScore(local(f, -maxAlong, 0)) ? maxAlong : -maxAlong;
        offsets.push(flush);
      }
      // 同时覆盖两轴边缘及角部；只沿中线取点会让餐区挡住整套会客组。
      const frontOffsets = [-1, 1, 0].map(side => side * Math.max(0, (across - pose.depth - clearance * 2) / 2));
      for (const offset of offsets) for (const front of frontOffsets) {
        const f = { ...pose, rotation: pose.rotation + turn }, p = local(f, offset, front);
        candidates.push({ clearance, item: { ...f, ...p }, score: kitchenScore(p) - Math.abs(offset) / 10000, tier });
      }
    }
  }
  // 主矩形中心采样常与会客组抢同一块空地；再扫房间自由区，优先靠厨房且拉开间距。
  const roomBox = bounds(r.polygon), baseRot = main[0]?.rotation ?? 0, step = 400;
  const axisCoords = (lo: number, hi: number) => {
    if (lo > hi + .5) return [];
    const mid = (lo + hi) / 2, n = Math.max(0, Math.floor((hi - lo) / step));
    const coords = Array.from({ length: n + 1 }, (_, i) => mid + (i - n / 2) * step);
    if (!coords.some(v => Math.abs(v - lo) < 80)) coords.unshift(lo);
    if (!coords.some(v => Math.abs(v - hi) < 80)) coords.push(hi);
    return coords;
  };
  const probed: { clearance: number; item: Furniture; score: number; tier: number }[] = [];
  for (const turn of [0, 90]) {
    const rot = baseRot + turn, rad = rot * Math.PI / 180, c = Math.abs(Math.cos(rad)), s = Math.abs(Math.sin(rad));
    const hx = (c * size[0] + s * size[1]) / 2 + 10, hy = (s * size[0] + c * size[1]) / 2 + 10;
    const xs = axisCoords(roomBox.minX + hx, roomBox.maxX - hx), ys = axisCoords(roomBox.minY + hy, roomBox.maxY - hy);
    for (const x of xs) for (const y of ys) {
      if (!contains(r.polygon, { x, y })) continue;
      const item = furniture("dining-set", size, x, y, rot);
      probed.push({ clearance: 0, item, score: kitchenScore(item), tier });
    }
  }
  probed.sort((a, b) => b.score - a.score);
  // 先按靠厨房排序再硬检，避免远端非法点耗尽配额。
  const freeCandidates: typeof candidates = [], firstFree: typeof candidates = [];
  for (const [index, c] of probed.entries()) {
    if (valid(c.item)) { freeCandidates.push(c); if (index < 48) firstFree.push(c); }
    if (freeCandidates.length === 48) break;
  }
  // 扩池保留原有主区域候选，不能用新网格点挤掉已验证过的摆放方向；按净距与厨房评分排序后先去重再硬检，避免浪费搜索配额。
  candidates.sort((a, b) => b.clearance - a.clearance || b.score - a.score);
  const checked: typeof candidates = [];
  for (const c of candidates) {
    if (checked.some(p => distance(p.item, c.item) < 300 && p.item.rotation === c.item.rotation && p.tier === c.tier)) continue;
    if (valid(c.item)) checked.push(c);
  }
  const unique = (list: typeof candidates) => list.sort((a,b)=>b.clearance-a.clearance||b.score-a.score)
    .filter((c,i,all)=>!all.slice(0,i).some(p=>distance(p.item,c.item)<300&&p.item.rotation===c.item.rotation&&p.tier===c.tier));
  const validCandidates = unique([...checked, ...freeCandidates]);
  const selected: Candidate[] = [];
  const fill = (pool: Candidate[], count: number) => {
    if (!selected.length && pool.length) selected.push(pool[0]);
    while (selected.length < count) {
      const remaining = pool.filter(c => !selected.includes(c)); if (!remaining.length) break;
      remaining.sort((a,b)=>Math.min(...selected.map(p=>distance(b.item,p.item)))-Math.min(...selected.map(p=>distance(a.item,p.item)))||b.score-a.score);
      selected.push(remaining[0]);
    }
  };
  if (limit > 6) fill(unique([...checked, ...firstFree]), 6);
  fill(validCandidates, limit);
  return selected;
}
function collectOppositeTV(d: Document, sofa: Furniture, floorElevation: number, r?: Region): Candidate[] {
  const forward=normal({x:Math.cos(sofa.rotation*Math.PI/180),y:Math.sin(sofa.rotation*Math.PI/180)}),result:Candidate[]=[];
  const wallSpans=r?roomWallSpans(d,r):undefined;
  for(const [tier,size] of catalog.categories["tv-cabinet"].sizes.entries())for(const [wallId,w] of Object.entries(d.walls)){
    if(w.structure==="virtual")continue;
    const a=d.nodes[w.a],b=d.nodes[w.b],u=unit(sub(b,a)),t=dot(sub(sofa,a),u),len=distance(a,b);
    if(Math.abs(dot(u,forward))>.05)continue;
    const reach=sofa.width/4;
    const rawBounds=wallSpans
      ? wallSpans.filter(s=>s.wallId===wallId&&dot(mul(normal(u),s.side),forward)<-.995).map(s=>[s.start+size[0]/2,s.end-size[0]/2] as const)
      : [[size[0]/2+w.thickness/2,len-size[0]/2-w.thickness/2] as const];
    for(const [minOff,maxOff] of rawBounds){
      const lo=Math.max(minOff,t-reach),hi=Math.min(maxOff,t+reach);
      if(lo>hi)continue;
      let spans=[[lo,hi]];
      for(const o of Object.values(d.openings).filter(o=>o.wallId===wallId&&(o.kind!=="window"||size[2]+floorElevation>w.bottom+o.sill))){
        const left=o.offset-(o.width+size[0])/2-10,right=o.offset+(o.width+size[0])/2+10;
        spans=spans.flatMap(([s,e])=>right<=s||left>=e?[[s,e]]:[[s,Math.min(e,left)],[Math.max(s,right),e]].filter(([s,e])=>s<=e));
      }
      for(const [s,e] of spans){
        const offset=Math.max(s,Math.min(e,t)),onWall=lerp(a,b,offset/len),separation=dot(sub(onWall,sofa),forward);
        if(separation<sofa.depth/2+1600)continue;
        // 偏移候选须容纳最小标准茶几（350 mm 腿部净距）及电视柜前 600 mm 使用净空，避免只补电视柜却挤掉茶几。
        if(Math.abs(offset-t)>1&&separation<sofa.depth/2+950+Math.min(...catalog.categories["coffee-table"].sizes.map(s=>s[1]))+w.thickness/2+size[1]+10)continue;
        const p=add(onWall,mul(forward,-(w.thickness/2+size[1]/2+10)));
        result.push({item:furniture("tv-cabinet",size,p.x,p.y,sofa.rotation+180),score:-separation-Math.abs(offset-t),wallId,tier});
      }
    }
  }
  return result;
}
// 电视柜仍在沙发对面的实墙；门窗错位时，允许中心在沙发中央半宽内对向偏移，并兼容被丁字墙拆分的共线实墙。
export function oppositeTV(d: Document, sofa: Furniture, floorElevation: number, r?: Region): Candidate[] {
  const result = collectOppositeTV(d, sofa, floorElevation, r);
  if (r) {
    const runs = mergedWallDocument(d);
    if (runs) {
      for (const c of collectOppositeTV(runs, sofa, floorElevation, r)) {
        if (!result.some(p => p.tier === c.tier && p.item.rotation === c.item.rotation && distance(p.item, c.item) < 200)) result.push(c);
      }
    }
  }
  return result.sort((a,b)=>a.tier-b.tier||b.score-a.score).slice(0,8);
}
