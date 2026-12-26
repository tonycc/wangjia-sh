import { isOpenShower } from "./shower";
import { clearsFloor, isWallMounted } from "./floor-items";
import { doorDirections } from "./door-directions";
// 布置共用的几何约束；候选与终检使用同一门区、使用空间口径。
import type { Document, Furniture, Point } from "./model";
import type { Region } from "./projection";
import { add, sub, mul, dot, unit, normal, box, polygon, bounds, contains, distance, type MultiPolygon, overlapArea, outsideArea } from "./geometry";
export const footprint = (f: Furniture) => box(f.x, f.y, f.width, f.depth, f.rotation);
export function local(f: Furniture, x: number, y: number): Point {
  const a = f.rotation * Math.PI / 180;
  return { x: f.x + x * Math.cos(a) - y * Math.sin(a), y: f.y + x * Math.sin(a) + y * Math.cos(a) };
}
// 宽门前的完整净空作为布置偏好；推拉门没有平开扇扫过的区域。
export function doorApproaches(d: Document): MultiPolygon[] { return openingZones(d, false).flatMap(g => g.zones); }
export function doorZones(d: Document): MultiPolygon[] { return openingZones(d, true).flatMap(g => g.zones); }
// 每扇门一组禁区（通行带 + 超出通行带的门扇扫掠区）；按门对应时必须用分组，不能按扁平下标。
export function doorZoneGroups(d: Document, slidingPassage = true): { id: string; zones: MultiPolygon[] }[] { return openingZones(d, slidingPassage); }
function openingZones(d: Document, slidingPassage: boolean): { id: string; zones: MultiPolygon[] }[] {
  const directions = doorDirections(d);
  return Object.entries(d.openings).filter(([, o]) => o.kind !== "window").map(([id, o]) => {
    const w = d.walls[o.wallId], a = d.nodes[w.a], u = unit(sub(d.nodes[w.b], a));
    const p = add(a, mul(u, o.offset));
    // 推拉门与无扇门洞保留与通行入口一致的中央 800 mm 净空，两侧各向房内延伸 1 m。
    // 小于 800 mm 的原有门洞仍由通路检查报告，不能靠缩窄禁区让家具通过。
    const width = slidingPassage && (o.kind === "sliding_door" || o.kind === "opening") ? 800 : Math.max(800, o.width);
    const passage = box(p.x, p.y, width, 2000, Math.atan2(u.y, u.x) * 180 / Math.PI);
    const swing = directions.get(id)?.swing;
    // 保留既有通行净空，补齐宽平开门超出通行带的真实扫掠区。
    // 已被矩形通行区完全覆盖的门扇无需重复加入，避免每个家具候选多做裁剪。
    const v = normal(u);
    const extra = swing?.clearance.filter(shape => shape.flat(2).some(([x, y]) =>
      Math.abs((x - p.x) * u.x + (y - p.y) * u.y) > width / 2 + 1e-6
      || Math.abs((x - p.x) * v.x + (y - p.y) * v.y) > 1000 + 1e-6)) ?? [];
    return { id, zones: [passage, ...extra] };
  });
}
export function entrances(d: Document, r: Region): Point[] {
  const points: Point[] = [];
  for (const o of Object.values(d.openings).filter(o => o.kind !== "window")) {
    const w = d.walls[o.wallId], a = d.nodes[w.a], u = unit(sub(d.nodes[w.b], a));
    const center = add(a, mul(u, o.offset));
    for (const side of [-1, 1]) {
      const p = add(center, mul(normal(u), side * (w.thickness / 2 + 450)));
      if (contains(r.polygon, p)) points.push(p);
    }
  }
  return points;
}
const NO_USAGE_CATEGORIES = new Set(["plant", "floor-lamp", "air-purifier", "floor-air-conditioner", "bay-cushion", "kitchen-island"]);
export function usage(f: Furniture, singleBedSide: 1 | -1 = 1): MultiPolygon[] {
  if (isOpenShower(f)) return [footprint(f)];
  // 900 方形柜是目录中的独占转角模块，开启面朝局部右前方。
  if(f.categoryId==="kitchen-cabinet"&&f.width===900&&f.depth===900){const p=local(f,700,700);return [box(p.x,p.y,500,500,f.rotation)];}
  // 茶几、边几从沙发上取用，地毯贴地，墙饰不占地面，均不单独预留使用区；
  // 绿植、落地灯等摆件与飘窗垫、岛台也不要求正面留出使用空间。
  if (f.categoryId === "coffee-table" || f.categoryId === "side-table" || NO_USAGE_CATEGORIES.has(f.categoryId) || clearsFloor(f)) return [];
  if (["bed", "kids-bed"].includes(f.categoryId)) return (f.width <= 1000 ? [singleBedSide] : [-1, 1]).map(side => {
    const p = local(f, side * (f.width / 2 + 300), 250);
    return box(p.x, p.y, 600, f.depth - 500, f.rotation);
  });
  // 餐桌椅组 1800 mm 进深已含桌宽（900 mm）与两侧餐椅（各 450 mm）；椅背外各留 350 mm 起坐与抽拉净空（距桌边 800 mm，总跨 2500 mm）。
  if (f.categoryId === "dining-set") return [-1, 1].map(side => {
    const p = local(f, 0, side * (f.depth / 2 + 175));
    return box(p.x, p.y, f.width, 350, f.rotation);
  });
  const p = local(f, 0, f.depth / 2 + 300);
  return [box(p.x, p.y, f.width, 600, f.rotation)];
}
// 双人床优先保留双侧通行；仅长边贴地面边界时允许从另一侧上下床。
// 使用空间规则供候选、编辑诊断和通路终检共用，不保存人为的左右侧标记。
// 茶几与沙发配套使用：茶几可以放进沙发前方的使用区，但与沙发正面至少留 300 mm 腿部空间。
// 其他家具仍不能占用沙发使用区；该例外在候选、放置检查、诊断与通路终检中口径一致。
export function sharesUsage(owner: Furniture, item: Furniture): boolean {
  // 休闲角的边几放在两把单椅之间，属于单椅的配套使用件。
  if (owner.categoryId === "lounge-chair" && item.categoryId === "side-table") return true;
  if (owner.categoryId !== "sofa" || item.categoryId !== "coffee-table") return false;
  const a = owner.rotation * Math.PI / 180, front = { x: -Math.sin(a), y: Math.cos(a) };
  return (item.x - owner.x) * front.x + (item.y - owner.y) * front.y - owner.depth / 2 - item.depth / 2 >= 300 - 1e-6;
}
// 通路终检用的「能走到使用区」范围：沙发前有配套茶几时，人从茶几两侧进出，范围向两侧各放宽 300 mm。
export function accessZones(f: Furniture, others: Furniture[]): MultiPolygon[] {
  // 沙发配茶几、单椅配边几：人从配套件两侧进出，可达范围向两侧各放宽 300 mm。
  if (others.some(o => sharesUsage(f, o) && (f.categoryId === "sofa" || overlapArea(footprint(o), usage(f)[0]) > 1))) {
    const p = local(f, 0, f.depth / 2 + 300);
    return [box(p.x, p.y, f.width + 600, 600, f.rotation)];
  }
  return usage(f);
}
export const isBed = (f: Furniture) => ["bed", "kids-bed"].includes(f.categoryId);
export const singleSidedBed = (f: Furniture) => isBed(f) && f.width <= 1000;
export function usageAlternatives(f: Furniture, room?: MultiPolygon): MultiPolygon[][] {
  if (singleSidedBed(f)) return [usage(f), usage(f,-1)];
  const full=usage(f), alternatives=[full];
  if(isBed(f)&&room)for(const side of [-1,1]){
    // 50 mm 探测带大部分在房间外，表示长边紧贴墙，而非被其他家具挤占。
    const p=local(f,side*(f.width/2+25),0),strip=box(p.x,p.y,50,f.depth-20,f.rotation);
    if(outsideArea(strip,room)>=50*(f.depth-20)*.75)alternatives.push([full[side===-1?1:0]]);
  }
  return alternatives;
}
export function clearUsageAlternatives(f: Furniture, room: MultiPolygon, others: Furniture[]): MultiPolygon[][] {
  return usageAlternatives(f,room).filter(zones => zones.every(z => outsideArea(z, room) <= 1 && others.every(o => isOpenShower(o) || clearsFloor(o) || sharesUsage(f, o) || overlapArea(z, footprint(o)) <= 1)));
}
export function usable(f: Furniture, room: MultiPolygon, others: Furniture[]): boolean {
  const items=[...others,f];
  // 使用区可共享，但不能被本体占用；每件家具必须存在一个完整可用的使用面组合。
  return items.every(item => clearUsageAlternatives(item,room,items.filter(o=>o!==item)).length>0);
}
// 窗前摆放规则（家具离开窗的墙 300 mm 以内、与窗洞水平重叠 50 mm 以上）。窗台按房间地面起算的绝对高度。
// 硬规则 blocksWindow（布置检查统一调用，所有摆放路径都经过）：背面或正面对窗、或床/沙发侧面对窗时，家具高于窗台即挡窗。
// 橱柜、马桶等端头靠近窗边的转角关系不算挡窗；开放淋浴区、地毯贴地不受限；墙饰与门窗的冲突按墙面另行判断。
// 软规则 backToWindow：床头、沙发靠背、洗手台/浴室柜背面对窗（即使低于窗台）不利于采光、开窗或用镜，
// 由方案比较尽量避开，但不为此丢掉核心家具或把双人床缩成单人床（见 layout.ts 的比较顺序）。
const BACK_NOT_TO_WINDOW = new Set(["bed", "kids-bed", "sofa", "washbasin", "vanity"]);
const SIDE_TO_WINDOW = new Set(["bed", "kids-bed", "sofa"]);
// 各面对窗的实际高度（与 3D 模型一致）：床只有床头板到全高，床侧和床尾是床垫高度；沙发侧面是扶手、正面是坐垫。
function faceHeight(f: Furniture, toward: number): number {
  if (isBed(f)) return toward > .7 ? f.height : f.height * .7;
  if (f.categoryId === "sofa") return toward > .7 ? f.height : toward < -.7 ? f.height * .55 : f.height * .8;
  return f.height;
}
function windowFaces(d: Document, r: Region, f: Furniture): { toward: number; high: boolean }[] {
  if (isOpenShower(f) || clearsFloor(f)) return [];
  const a = f.rotation * Math.PI / 180, ux = Math.cos(a), uy = Math.sin(a), back = { x: Math.sin(a), y: -Math.cos(a) };
  const corners = [[-1, -1], [1, -1], [1, 1], [-1, 1]].map(([i, j]) => ({ x: f.x + ux * i * f.width / 2 - uy * j * f.depth / 2, y: f.y + uy * i * f.width / 2 + ux * j * f.depth / 2 }));
  const floor = r.room.floorElevation ?? 0, faces: { toward: number; high: boolean }[] = [];
  for (const o of Object.values(d.openings)) {
    if (o.kind !== "window") continue;
    const w = d.walls[o.wallId], start = d.nodes[w.a], u = unit(sub(d.nodes[w.b], start)), n = normal(u);
    const side = Math.sign(dot(sub(f, start), n)) || 1, gap = Math.min(...corners.map(p => side * dot(sub(p, start), n))) - w.thickness / 2;
    if (gap > 300) continue;
    const along = corners.map(p => dot(sub(p, start), u)), lo = Math.max(Math.min(...along), o.offset - o.width / 2), hi = Math.min(Math.max(...along), o.offset + o.width / 2);
    if (hi - lo <= 50) continue;
    // toward > 0.7：背面朝窗；< -0.7：正面朝窗；其余为侧面朝窗。
    const toward = -side * dot(back, n);
    faces.push({ toward, high: floor + faceHeight(f, toward) > w.bottom + o.sill });
  }
  return faces;
}
export function blocksWindow(d: Document, r: Region, f: Furniture): boolean {
  return windowFaces(d, r, f).some(({ toward, high }) => high && (Math.abs(toward) > .7 || SIDE_TO_WINDOW.has(f.categoryId)));
}
export function backToWindow(d: Document, r: Region, f: Furniture): boolean {
  return BACK_NOT_TO_WINDOW.has(f.categoryId) && windowFaces(d, r, f).some(({ toward }) => toward > .7);
}
// 同一候选会参加多组比较；静态裁剪只做一次，组合冲突先做包围框排除。
export function placementChecker(d: Document, r: Region, reserved: MultiPolygon[], usageArea = r.polygon) {
  const staticChecks = new WeakMap<Furniture, boolean>();
  const shapes = new WeakMap<Furniture, { body: MultiPolygon; choices: MultiPolygon[][] }>();
  const boxes = new WeakMap<MultiPolygon, ReturnType<typeof bounds>>();
  const shape = (f: Furniture) => {
    let value = shapes.get(f);
    if (!value) { value = { body: footprint(f), choices: usageAlternatives(f,usageArea).filter(zones=>zones.every(z=>outsideArea(z,usageArea)<=1)) }; shapes.set(f, value); }
    return value;
  };
  const extent = (p: MultiPolygon) => {
    let value = boxes.get(p);
    if (!value) { value = bounds(p); boxes.set(p, value); }
    return value;
  };
  const overlaps = (a: MultiPolygon, b: MultiPolygon) => {
    const x = extent(a), y = extent(b);
    if (x.maxX <= y.minX || y.maxX <= x.minX || x.maxY <= y.minY || y.maxY <= x.minY) return false;
    return overlapArea(a, b) > 1;
  };
  const beams = Object.values(d.structuralElements).filter(e => e.kind === "beam" && e.bottom != null && e.top != null)
    .map(e => ({ bottom: e.bottom!, top: e.top!, polygon: polygon(e.polygon) }));
  return (f: Furniture, others: Furniture[]) => {
    const { body, choices } = shape(f);
    let valid = staticChecks.get(f);
    if (valid == null) {
      valid = (!isOpenShower(f) || r.room.type === "bathroom") && outsideArea(body, r.polygon) <= 1 && choices.length > 0 && !blocksWindow(d, r, f)
        && (isOpenShower(f) || isWallMounted(f) || !reserved.some(z => overlaps(body, z))) && !beams.some(e => (r.room.floorElevation ?? 0) + (f.elevation ?? 0) + f.height > e.bottom
          && (r.room.floorElevation ?? 0) + (f.elevation ?? 0) < e.top && overlaps(body, e.polygon));
      staticChecks.set(f, valid);
    }
    if (valid && clearsFloor(f)) return true;
    const solid = others.filter(o => !clearsFloor(o));
    return valid && !solid.some(o=>overlaps(body,shape(o).body)) && choices.some(zones=>zones.every(z=>solid.every(o=>isOpenShower(o)||sharesUsage(f,o)||!overlaps(z,shape(o).body)))) && !solid.some(o => {
      const other=shape(o);
      if(overlaps(body,other.body))return true;
      if(sharesUsage(o,f))return false;
      // 不能为了容纳新家具，把床的使用侧切换到已被第三件家具占据的一侧。
      return !isOpenShower(f) && !other.choices.some(zones=>zones.every(z=>!overlaps(body,z)
        && (!isBed(o) || solid.every(p=>p===o||!overlaps(z,shape(p).body)))));
    });
  };
}
export interface MainRegion { center: Point; width: number; depth: number; rotation: number }
// 沿最长实体墙摆正，用直方图最大矩形提取最多三块主区域。最终摆放仍精确裁剪。
export function mainRegions(d: Document, r: Region, reserved: MultiPolygon[]): MainRegion[] {
  const walls = Object.values(d.walls).filter(w => w.structure !== "virtual").filter(w => {
    const a = d.nodes[w.a], b = d.nodes[w.b], n = normal(unit(sub(b, a))), p = mul(add(a, b), .5);
    return [-1, 1].some(s => contains(r.polygon, add(p, mul(n, s * (w.thickness / 2 + 20)))));
  }).sort((a, b) => distance(d.nodes[b.a], d.nodes[b.b]) - distance(d.nodes[a.a], d.nodes[a.b]));
  const v = walls[0] ? sub(d.nodes[walls[0].b], d.nodes[walls[0].a]) : { x: 1, y: 0 };
  const angle = Math.atan2(v.y, v.x), c = Math.cos(angle), s = Math.sin(angle);
  const transform = (p: Point) => ({ x: p.x * c + p.y * s, y: -p.x * s + p.y * c });
  const restore = (x: number, y: number) => ({ x: x * c - y * s, y: x * s + y * c });
  const p = r.polygon.map(rings => rings.map(ring => ring.map(([x, y]) => { const q = transform({ x, y }); return [q.x, q.y] as [number, number]; })));
  const b = bounds(p), width = b.maxX - b.minX, depth = b.maxY - b.minY;
  let cell = Math.max(50, Math.sqrt(width * depth / 40000));
  while (Math.ceil(width / cell) * Math.ceil(depth / cell) > 40000) cell *= 1.01;
  const cols = Math.ceil(width / cell), rows = Math.ceil(depth / cell), free = new Uint8Array(cols * rows);
  // 先按包围框筛掉与本房间无关的门区，逐格判断时也先比包围框（框外的点必不在多边形内）。
  const room = bounds(r.polygon), zones = reserved.map(z => ({ z, e: bounds(z) }))
    .filter(({ e }) => !(e.maxX < room.minX || e.minX > room.maxX || e.maxY < room.minY || e.minY > room.maxY));
  for (let y = 0; y < rows; y++) for (let x = 0; x < cols; x++) {
    const world = restore(b.minX + (x + .5) * cell, b.minY + (y + .5) * cell);
    free[y * cols + x] = contains(r.polygon, world) && !zones.some(({ z, e }) => world.x >= e.minX && world.x <= e.maxX && world.y >= e.minY && world.y <= e.maxY && contains(z, world)) ? 1 : 0;
  }
  const result: MainRegion[] = [];
  for (let part = 0; part < 3; part++) {
    const heights = new Int32Array(cols); let best = { area: 0, x: 0, y: 0, w: 0, h: 0 };
    for (let y = 0; y < rows; y++) {
      const stack: number[] = [];
      for (let x = 0; x <= cols; x++) {
        if (x < cols) heights[x] = free[y * cols + x] ? heights[x] + 1 : 0;
        while (stack.length && (x === cols || heights[stack[stack.length - 1]] > heights[x])) {
          const h = heights[stack.pop()!], start = stack.length ? stack[stack.length - 1] + 1 : 0, w = x - start;
          if (h * w > best.area) best = { area: h * w, x: start, y: y - h + 1, w, h };
        }
        stack.push(x);
      }
    }
    if (!best.area) break;
    result.push({ center: restore(b.minX + (best.x + best.w / 2) * cell, b.minY + (best.y + best.h / 2) * cell), width: best.w * cell, depth: best.h * cell, rotation: angle * 180 / Math.PI });
    for (let y = best.y; y < best.y + best.h; y++) free.fill(0, y * cols + best.x, y * cols + best.x + best.w);
  }
  return result;
}
