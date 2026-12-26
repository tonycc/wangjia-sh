// 布局质量指标：把「放得好不好」量化为可回归的数值，供评分、诊断与测试共用。
// 只读取文档几何，不修改家具；数值口径见户型布局优化报告的验收标准。
import type { Document, Furniture, Point } from "./model";
import { regions, type Region } from "./projection";
import { add, sub, mul, unit, normal, dot, distance, contains, area, lerp } from "./geometry";
import { local } from "./layout-space";
import { isWallMounted } from "./floor-items";
import { roomWallSpans, type WallSpan } from "./layout-candidates";
import { passageTopology } from "./circulation-topology";

export interface QualityMetric { roomId: string; room: string; key: string; label: string; value: number | null; target: string; passed: boolean }
export interface BackSupport { span: WallSpan; offset: number; free: [number, number] }

const COUNTER = ["sink", "stove", "kitchen-cabinet"];
// 墙饰不计入地面布局指标，否则衣柜旁的挂画会算进墙面利用率。
const inRoom = (d: Document, r: Region) => Object.values(d.furniture).filter(f => !isWallMounted(f) && contains(r.polygon, f));
const forward = (f: Furniture) => { const a = f.rotation * Math.PI / 180; return { x: -Math.sin(a), y: Math.cos(a) }; };

// 家具背面贴靠的本房间内墙段：返回墙段、家具中心在墙上的位置，以及扣除门洞后的连续可用区间。
export function backSupport(d: Document, r: Region, f: Furniture, spans = roomWallSpans(d, r)): BackSupport | undefined {
  const back = local(f, 0, -f.depth / 2);
  for (const span of spans) {
    const w = d.walls[span.wallId], a = d.nodes[w.a], b = d.nodes[w.b], u = unit(sub(b, a)), n = mul(normal(u), span.side);
    const gap = dot(sub(back, a), n) - w.thickness / 2, t = dot(sub(f, a), u);
    if (gap < -5 || gap > 40 || t < span.start - 5 || t > span.end + 5 || Math.abs(dot(forward(f), n)) < .99) continue;
    let free: [number, number] = [span.start, span.end];
    for (const o of Object.values(d.openings).filter(o => o.wallId === span.wallId && (o.kind !== "window" || f.height > w.bottom + o.sill - (r.room.floorElevation ?? 0)))) {
      const lo = o.offset - o.width / 2, hi = o.offset + o.width / 2;
      if (hi <= free[0] || lo >= free[1]) continue;
      if (hi <= t) free = [Math.max(free[0], hi), free[1]]; else if (lo >= t) free = [free[0], Math.min(free[1], lo)];
    }
    return { span, offset: t, free };
  }
  return undefined;
}

// 两件柜体在同一条台面上相接（端面贴合、正面朝向一致或成直角）的接触长度。
function touching(a: Furniture, b: Furniture): boolean {
  const ra = a.rotation * Math.PI / 180, dx = b.x - a.x, dy = b.y - a.y;
  const x = Math.abs(dx * Math.cos(ra) + dy * Math.sin(ra)), y = Math.abs(-dx * Math.sin(ra) + dy * Math.cos(ra));
  const turn = ((b.rotation - a.rotation) % 180 + 180) % 180, right = Math.abs(turn - 90) < .5;
  const bw = right ? b.depth : b.width, bd = right ? b.width : b.depth;
  return Math.abs(x - (a.width + bw) / 2) <= 5 && (a.depth + bd) / 2 - y >= 100 || Math.abs(y - (a.depth + bd) / 2) <= 5 && (a.width + bw) / 2 - x >= 100;
}

export function counterChains(items: Furniture[]): Furniture[][] {
  const modules = items.filter(f => COUNTER.includes(f.categoryId)), seen = new Set<Furniture>(), chains: Furniture[][] = [];
  for (const start of modules) {
    if (seen.has(start)) continue;
    const chain = [start]; seen.add(start);
    for (let i = 0; i < chain.length; i++) for (const m of modules) if (!seen.has(m) && touching(chain[i], m)) { seen.add(m); chain.push(m); }
    chains.push(chain);
  }
  return chains.sort((a, b) => b.reduce((s, f) => s + f.width, 0) - a.reduce((s, f) => s + f.width, 0));
}

function metric(r: Region, key: string, label: string, value: number | null, target: string, passed: boolean): QualityMetric {
  return { roomId: r.id, room: r.room.name, key, label, value: value === null ? null : Math.round(value), target, passed };
}

export function bedroomMetrics(d: Document, r: Region, items = inRoom(d, r)): QualityMetric[] {
  const result: QualityMetric[] = [], bed = items.find(f => f.categoryId === "bed" || f.categoryId === "kids-bed");
  if (bed) {
    const support = backSupport(d, r, bed);
    // 10 m² 以上的卧室以扣除门洞后的可用墙段居中；墙段不足以容纳床与两侧床头柜、或小卧室优先通行与衣柜时允许贴边。
    const room = support ? support.free[1] - support.free[0] : 0;
    const deviation = support ? Math.abs(support.offset - (support.free[0] + support.free[1]) / 2) : null;
    const centered = !!support && (deviation! <= 100 || room < bed.width + 2 * 450 || area(r.polygon) < 10e6);
    result.push(metric(r, "bed-centered", "床头靠墙并在墙段居中", deviation, "≤ 100 mm", centered));
    const stands = items.filter(f => f.categoryId === "nightstand" && distance(f, local(bed, Math.sign(dot(sub(f, bed), { x: Math.cos(bed.rotation * Math.PI / 180), y: Math.sin(bed.rotation * Math.PI / 180) })) * (bed.width / 2 + f.width / 2 + 20), -bed.depth / 2 + f.depth / 2)) < 150);
    // 按床头墙实际能容纳的数量要求：两侧各需 450 mm；单人床只要求 1 个。
    const left = support ? support.offset - bed.width / 2 - support.free[0] : 0, right = support ? support.free[1] - support.offset - bed.width / 2 : 0;
    const fits = Number(left >= 450) + Number(right >= 450), want = Math.min(bed.width >= 1500 ? 2 : 1, fits);
    result.push(metric(r, "nightstands", "床头柜数量", stands.length, `${want} 个（床头墙可容纳）`, stands.length >= want));
  }
  const wardrobe = items.find(f => f.categoryId === "wardrobe");
  if (wardrobe) {
    // 衣柜所在墙段的利用率：同一墙段上靠墙的衣柜、书桌、书架等总宽占可用长度的比例。
    const spans = roomWallSpans(d, r), support = backSupport(d, r, wardrobe, spans), free = support ? support.free[1] - support.free[0] : 0;
    const used = support ? items.filter(f => { const s = backSupport(d, r, f, [support.span]); return !!s && s.offset >= support.free[0] && s.offset <= support.free[1]; }).reduce((n, f) => n + f.width, 0) : 0;
    const coverage = free > 0 ? Math.min(100, used / free * 100) : null;
    result.push(metric(r, "wardrobe-coverage", "衣柜所在墙面利用率（%）", coverage, "≥ 80%", coverage !== null && coverage >= 80));
  }
  return result;
}

export function livingMetrics(d: Document, r: Region, items = inRoom(d, r)): QualityMetric[] {
  const result: QualityMetric[] = [], sofa = items.find(f => f.categoryId === "sofa");
  if (!sofa) return result;
  const f = forward(sofa), side = { x: f.y, y: -f.x };
  const coffee = items.find(c => c.categoryId === "coffee-table");
  if (coffee) {
    const gap = dot(sub(coffee, sofa), f) - sofa.depth / 2 - coffee.depth / 2;
    result.push(metric(r, "coffee-gap", "茶几与沙发净距（mm）", gap, "350–450 mm", gap >= 350 && gap <= 450));
  }
  const tv = items.find(c => c.categoryId === "tv-cabinet");
  if (tv) {
    const offset = Math.abs(dot(sub(tv, sofa), side));
    result.push(metric(r, "tv-axis", "电视柜与沙发中轴偏差（mm）", offset, "≤ 150 mm", offset <= 150));
    // 观看距离按沙发正面到电视柜正面计；过远（大客厅两端对放）同样不合格。
    const viewing = dot(sub(tv, sofa), f) - sofa.depth / 2 - tv.depth / 2;
    result.push(metric(r, "tv-distance", "沙发到电视柜观看距离（mm）", viewing, "1800–3600 mm", viewing >= 1800 && viewing <= 3600));
  }
  return result;
}

export function kitchenMetrics(d: Document, r: Region, items = inRoom(d, r)): QualityMetric[] {
  // 主台面（含水槽）与副台面（U 形、双排的另一段）都计入台面长度；转角柜按 900 mm 计。
  const chains = counterChains(items);
  const length = chains.reduce((sum, chain) => sum + chain.reduce((s, f) => s + f.width, 0), 0);
  // 6 m² 以上按 U/L 形要求 3600 mm（对比样本保留标准冰箱时三面墙的可用上限约 3.7 m）。
  const target = area(r.polygon) >= 6e6 ? 3600 : 2400;
  const result = [metric(r, "counter-length", "台面总长（mm）", length, `≥ ${target} mm`, length >= target)];
  const fridge = items.find(f => f.categoryId === "refrigerator");
  if (fridge) {
    const joined = chains.some(chain => chain.some(m => touching(fridge, m)));
    result.push(metric(r, "fridge-in-run", "冰箱紧邻台面", joined ? 1 : 0, "紧邻", joined));
  }
  return result;
}
export function entryMetrics(d: Document, rs: Region[]): QualityMetric[] {
  const topology = passageTopology(d, rs), entry = topology.entry;
  if (!entry || !entry.sides.length) return [];
  const room = rs.find(r => r.id === entry.sides[0].roomId);
  if (!room) return [];
  const cabinet = Object.values(d.furniture).some(f => f.categoryId === "shoe-cabinet" && distance(f, entry.center) <= 1500 + f.width / 2);
  return [metric(room, "entry-storage", "入户门 1.5 m 内有鞋柜", cabinet ? 1 : 0, "有", cabinet)];
}

interface ZoningAnchors { kitchen?: Point; daylight?: Point }
const zoningCache = new WeakMap<Region, { document: Document; anchors: ZoningAnchors }>();
function livingDiningAnchors(d: Document, r: Region): ZoningAnchors {
  const cached = zoningCache.get(r);
  if (cached?.document === d) return cached.anchors;
  const rs = regions(d).filter(v => !v.parentRoomId);
  const kitchens = rs.filter(v => v.room.type === "kitchen");
  const balconies = rs.filter(v => v.room.type === "balcony");
  const doorPoints = (targets: Region[]) => {
    if (!targets.length) return [];
    const points: { point: Point; shared: boolean }[] = [];
    for (const o of Object.values(d.openings).filter(v => v.kind !== "window")) {
      const w = d.walls[o.wallId];
      if (!w || w.structure === "virtual") continue;
      const a = d.nodes[w.a], u = unit(sub(d.nodes[w.b], a)), n = normal(u), center = add(a, mul(u, o.offset));
      const probe = (side: number) => add(center, mul(n, side * (w.thickness / 2 + 40)));
      const touchesTarget = [-1, 1].some(s => targets.some(t => contains(t.polygon, probe(s))));
      if (!touchesTarget) continue;
      const shared = [-1, 1].some(s => contains(r.polygon, probe(s)));
      points.push({ point: center, shared });
    }
    for (const w of Object.values(d.walls).filter(v => v.structure === "virtual")) {
      const mid = lerp(d.nodes[w.a], d.nodes[w.b], .5), n = normal(unit(sub(d.nodes[w.b], d.nodes[w.a])));
      const touchesTarget = [-1, 1].some(s => targets.some(t => contains(t.polygon, add(mid, mul(n, s * 40)))));
      const shared = [-1, 1].some(s => contains(r.polygon, add(mid, mul(n, s * 40))));
      if (touchesTarget && shared) points.push({ point: mid, shared: true });
    }
    const direct = points.filter(p => p.shared);
    return (direct.length ? direct : points).map(p => p.point);
  };
  const nearest = (pts: Point[]) => pts.length ? pts.reduce((best, p) => distance(p, r.room.anchor) < distance(best, r.room.anchor) ? p : best, pts[0]) : undefined;
  const kitchen = nearest(doorPoints(kitchens)) ?? nearest(kitchens.map(k => k.room.anchor));
  let daylight = nearest(doorPoints(balconies));
  if (!daylight) {
    let bestWidth = 0;
    for (const o of Object.values(d.openings).filter(v => v.kind === "window" && v.width >= 1200)) {
      const w = d.walls[o.wallId];
      if (!w || w.structure === "virtual") continue;
      const a = d.nodes[w.a], u = unit(sub(d.nodes[w.b], a)), n = normal(u), center = add(a, mul(u, o.offset));
      if ([-1, 1].some(s => contains(r.polygon, add(center, mul(n, s * (w.thickness / 2 + 40))))) && o.width > bestWidth) {
        bestWidth = o.width; daylight = center;
      }
    }
  }
  const anchors = { kitchen, daylight };
  zoningCache.set(r, { document: d, anchors });
  return anchors;
}

// 客餐厅分区硬性惩罚（≤ 0，排在家具尺寸档之前）：只惩罚「会客比餐桌更贴厨房」的客餐倒置，
// 或无餐桌分支中会客组占住近厨半区；一旦已处于正确分区即封顶为 0，绝不为多贴近阳台几百毫米牺牲大沙发规格。
export function livingDiningZoningPenalty(d: Document, r: Region, items: Furniture[]): number {
  const sofa = items.find(f => f.categoryId === "sofa"), dining = items.find(f => f.categoryId === "dining-set");
  if (!sofa) return 0;
  const { kitchen, daylight } = livingDiningAnchors(d, r);
  const tv = items.find(f => f.categoryId === "tv-cabinet"), coffee = items.find(f => f.categoryId === "coffee-table");
  const livingCenter = tv ? { x: (sofa.x + tv.x) / 2, y: (sofa.y + tv.y) / 2 } : coffee ? { x: (sofa.x + coffee.x) / 2, y: (sofa.y + coffee.y) / 2 } : sofa;
  let penalty = 0;
  if (kitchen && dining) {
    const dk = (distance(livingCenter, kitchen) - distance(dining, kitchen)) / 1000;
    // 横厅并排摆放留 600 mm 容差；超过容差的纵向倒置按幅度扣分。
    if (dk < -.6) penalty -= Math.min(2, Math.ceil((-dk - .6) * 2) * .5);
    else if (dk < -.25) penalty -= .25;
  } else if (kitchen && daylight) {
    // 无餐桌回退分支：若会客组抢占了明显更靠近厨房的一侧，扣分以便优先停在靠阳台半区。
    if (distance(livingCenter, kitchen) + 400 < distance(livingCenter, daylight)) penalty -= 1;
  }
  return penalty;
}

// 同规格档内的连续分区偏好分（排在 -reduced 之后比较）：餐区越近厨、会客区越近阳台/主采光口越优。
export function livingDiningZoningPreference(d: Document, r: Region, items: Furniture[]): number {
  if (r.room.type !== "living_dining") return 0;
  const sofa = items.find(f => f.categoryId === "sofa"), dining = items.find(f => f.categoryId === "dining-set");
  if (!sofa && !dining) return 0;
  const { kitchen, daylight } = livingDiningAnchors(d, r);
  const tv = items.find(f => f.categoryId === "tv-cabinet"), coffee = items.find(f => f.categoryId === "coffee-table");
  const livingCenter = sofa ? (tv ? { x: (sofa.x + tv.x) / 2, y: (sofa.y + tv.y) / 2 } : coffee ? { x: (sofa.x + coffee.x) / 2, y: (sofa.y + coffee.y) / 2 } : sofa) : undefined;
  let score = 0;
  if (kitchen && dining && livingCenter) {
    const dk = (distance(livingCenter, kitchen) - distance(dining, kitchen)) / 1000;
    score += Math.max(-2, Math.min(1, dk / 2));
  }
  if (livingCenter && daylight && kitchen) {
    const span = Math.max(1500, distance(kitchen, daylight));
    const shift = (distance(livingCenter, kitchen) - distance(livingCenter, daylight)) / span;
    score += Math.max(-.75, Math.min(.75, shift * .75));
  } else if (livingCenter && daylight) {
    score += Math.max(0, .5 - distance(livingCenter, daylight) / 8000);
  }
  return score;
}

// 方案比较用的连续质量分：卧室看床头居中、床头柜空间与衣柜占墙比例；客厅看茶几距离与电视柜中轴（客餐厅另计防倒置惩罚）。
export function compositionScore(d: Document, r: Region, items: Furniture[]): number {
  if (r.room.type === "bedroom") {
    let score = 0;
    const bed = items.find(f => f.categoryId === "bed" || f.categoryId === "kids-bed"), spans = roomWallSpans(d, r);
    if (bed) {
      const s = backSupport(d, r, bed, spans);
      if (s) {
        const left = s.offset - bed.width / 2 - s.free[0], right = s.free[1] - s.offset - bed.width / 2;
        score += 1 + Math.min(1, Math.max(0, Math.min(left, 450)) / 450) * .5 + Math.min(1, Math.max(0, Math.min(right, 450)) / 450) * .5;
        score -= Math.min(1, Math.abs(left - right) / 2 / 1000) * (left + right >= 900 ? 1 : .3);
      }
    }
    const wardrobe = items.find(f => f.categoryId === "wardrobe");
    if (wardrobe) { const s = backSupport(d, r, wardrobe, spans); if (s) score += Math.min(1, wardrobe.width / Math.max(1, s.free[1] - s.free[0])); }
    return score;
  }
  // 观看距离只作诊断：电视柜只能落在沙发对面墙，计入排序会为缩短距离牺牲家具规格。
  if (r.room.type === "living" || r.room.type === "living_dining") {
    const base = livingMetrics(d, r, items).filter(m => m.passed && m.key !== "tv-distance").length;
    return r.room.type === "living_dining" ? base + livingDiningZoningPenalty(d, r, items) : base;
  }
  return 0;
}

export function layoutQuality(d: Document, rs = regions(d)): QualityMetric[] {
  const result: QualityMetric[] = [];
  for (const r of rs) {
    if (r.parentRoomId) continue;
    if (r.room.type === "bedroom") result.push(...bedroomMetrics(d, r));
    if (r.room.type === "living" || r.room.type === "living_dining") result.push(...livingMetrics(d, r));
    if (r.room.type === "kitchen") result.push(...kitchenMetrics(d, r));
  }
  result.push(...entryMetrics(d, rs));
  return result;
}
