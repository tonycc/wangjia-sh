// 连续厨房以相邻落地柜表达；不引入台面重叠、模型绑定或持久化组字段。
import type { Document, Furniture } from "./model";
import type { Region } from "./projection";
import { catalog, furniture, wallRunCandidates } from "./layout-candidates";
import { distance, projection, lerp } from "./geometry";
import { local } from "./layout-space";
export interface KitchenOption { items: Furniture[]; reduced: number; score: number }
export function kitchenOptions(d: Document, r: Region, accept: (f: Furniture, others: Furniture[]) => boolean): KitchenOption[] {
  const options: KitchenOption[] = [];
  const sink = catalog.categories.sink.sizes[0], stove = catalog.categories.stove.sizes[0];
  // 普通柜位于水槽和灶台之间，作为备餐区；先尝试宽档，再尝试标准窄档。
  const counters = catalog.categories["kitchen-cabinet"].sizes.filter(s=>s[1]===600);
  const anchors = wallRunCandidates(d, r, counters.map(c => [sink[0] + c[0] + stove[0], c[1], c[2]]));
  const keyed: { option: KitchenOption; key: string }[] = [];
  for (const anchor of anchors) for (const reverse of [false, true]) {
    const counter = counters[anchor.tier], width = anchor.item.width;
    const modules: [string, number[]][] = reverse ? [["stove", stove], ["kitchen-cabinet", counter], ["sink", sink]]
      : [["sink", sink], ["kitchen-cabinet", counter], ["stove", stove]];
    const items: Furniture[] = []; let x = -width / 2;
    for (const [category, size] of modules) {
      const point = local(anchor.item, x + size[0] / 2, 0);
      const item = furniture(category, size, point.x, point.y, anchor.item.rotation);
      if (!accept(item, items)) break;
      items.push(item); x += size[0];
    }
    if (items.length === modules.length) {
      const option = { items, reduced: anchor.tier, score: anchor.score };
      options.push(option); keyed.push({ option, key: `${anchor.tier}:${anchor.wallId}:${anchor.item.rotation}` });
    }
  }
  // 每档、每面墙先保留一个有效组合，避免同一墙的镜像耗尽终态配额。
  const selected: KitchenOption[] = [], keys = new Set<string>();
  for (const { option, key } of keyed) if (!keys.has(key)) { keys.add(key); selected.push(option); }
  // 各种形态一起参选；一字形存在不代表转角方案没有价值。
  const straight = [...selected, ...options.filter(o => !selected.includes(o))].slice(0, 8);
  const bent = bentKitchenOptions(d, r, accept);
  return [...straight.slice(0, 4), ...bent.slice(0, 4), ...straight.slice(4), ...bent.slice(4)];
}

// 相邻模块需有至少 100 mm 的接触边；仅角点相碰不算连续台面。
function adjacent(a: Furniture, b: Furniture): boolean {
  if (Math.abs(a.height - b.height) > 2) return false;
  const turn = ((b.rotation - a.rotation) % 180 + 180) % 180;
  if (Math.min(turn, 180 - turn) > .01 && Math.abs(turn - 90) > .01) return false;
  const radians = a.rotation * Math.PI / 180, dx = b.x - a.x, dy = b.y - a.y;
  const x = Math.abs(dx * Math.cos(radians) + dy * Math.sin(radians)), y = Math.abs(-dx * Math.sin(radians) + dy * Math.cos(radians));
  const width = Math.abs(turn - 90) < .01 ? b.depth : b.width, depth = Math.abs(turn - 90) < .01 ? b.width : b.depth;
  return Math.abs(x - (a.width + width) / 2) <= 2 && (a.depth + depth) / 2 - y >= 100
    || Math.abs(y - (a.depth + depth) / 2) <= 2 && (a.width + width) / 2 - x >= 100;
}
export function kitchenIssues(items: Furniture[]): string[] {
  const modules = items.filter(f => ["sink", "stove", "kitchen-cabinet"].includes(f.categoryId));
  if (!["sink", "stove", "kitchen-cabinet"].every(c => modules.some(f => f.categoryId === c))) return [];
  // 按相接关系分段：水槽与灶台所在的主台面必须连续；U 形、双排厨房允许另有副台面，
  // 但副台面须与主台面同高，并且总长不少于 1200 mm 或带有冰箱，零散单柜仍视为未形成连续台面。
  const runs: Furniture[][] = [], seen = new Set<Furniture>();
  for (const start of modules) {
    if (seen.has(start)) continue;
    const run = [start]; seen.add(start);
    for (let i = 0; i < run.length; i++) for (const f of modules) if (!seen.has(f) && adjacent(run[i], f)) { seen.add(f); run.push(f); }
    runs.push(run);
  }
  const main = runs.find(run => run.some(f => f.categoryId === "sink"));
  const fridges = items.filter(f => f.categoryId === "refrigerator");
  const valid = !!main && main.some(f => f.categoryId === "stove") && runs.every(run => run === main
    || run.every(f => Math.abs(f.height - main[0].height) <= 2) && (run.reduce((n, f) => n + f.width, 0) >= 1200 || run.some(f => fridges.some(g => adjacent(f, { ...g, height: f.height })))));
  const reasons = valid ? [] : ["厨房柜体未形成连续台面"];
  if (modules.some(a => a.categoryId === "sink" && modules.some(b => b.categoryId === "stove" && adjacent(a, b))))
    reasons.push("水槽与灶台之间缺少备餐柜");
  return reasons;
}

// 转角柜独占角落；相邻水槽柜/灶台柜互不重叠，沿两面或三面实体墙布置。
export function bentKitchenOptions(d:Document,r:Region,accept:(f:Furniture,others:Furniture[])=>boolean):KitchenOption[]{
  const result:KitchenOption[]=[];
  for(const anchor of wallRunCandidates(d,r,[[900,900,850]]))for(const turn of [0,90,180,270]){
    const corner={...anchor.item,rotation:(anchor.item.rotation+turn)%360};
    const module=(category:string,size:number[],x:number,y:number,angle:number)=>{const p=local(corner,x,y);return furniture(category,size,p.x,p.y,corner.rotation+angle);};
    const variants=[
      [corner,module("sink",[800,600,850],850,-150,0),module("stove",[800,600,850],-150,850,270)],
      [corner,module("stove",[800,600,850],850,-150,0),module("sink",[800,600,850],-150,850,270)],
      [corner,module("sink",[800,600,850],850,-150,0),module("kitchen-cabinet",[900,900,850],1700,0,90),module("stove",[800,600,850],1850,850,90),module("kitchen-cabinet",[600,600,850],-150,750,270)],
    ];
    for(const items of variants){
      if(!items.every(f => supportedCounter(d, r, f)))continue;
      const placed:Furniture[]=[];for(const f of items){if(!accept(f,placed))break;placed.push(f);}
      if(placed.length===items.length&&!kitchenIssues(items).length)result.push({items,reduced:0,score:anchor.score});
      if(result.length>=8)return result;
    }
  }
  return result;
}

// 扩展柜也必须有实体墙支撑，并避开低窗和门洞。
export function supportedCounter(d:Document,r:Region,f:Furniture):boolean { return Object.entries(d.walls).some(([id,w])=>{
    if(w.structure==="virtual")return false;const p=local(f,0,-f.depth/2),a=d.nodes[w.a],b=d.nodes[w.b],t=projection(p,a,b);
    if (!(t>=0&&t<=1&&Math.abs(distance(p,lerp(a,b,t))-w.thickness/2)<=15)) return false;
    // 转角附属柜与锚点执行相同的门窗规则，不能沿整面低窗或落地窗补灶台。
    const offset=t*distance(a,b);
    return !Object.values(d.openings).some(o=>o.wallId===id && (o.kind!=="window" || f.height+(r.room.floorElevation??0)>w.bottom+o.sill)
      && Math.abs(o.offset-offset)<(o.width+f.width)/2+10);
  })
}
