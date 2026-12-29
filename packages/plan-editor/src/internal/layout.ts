import { RECESS_NOTE } from "./window-recess";
// 默认布局仅用于新方案；已保存家具保持原样。按确定性预算比较功能组。
import { roomRequirements, roomTemplate } from "./room-requirements";
import { optionalFurniture } from "./optional-layout";
import { improveBathroom } from "./bathroom-composition";
import { bedDoorRank, roomCompositionPreference } from "./room-composition";
import { roomOptions } from "./room-options";
import { clone, type Document, type Furniture } from "./model";
import { regions } from "./projection";
import { contains, bounds, intersection, area, box, type MultiPolygon, overlapArea, outsideArea } from "./geometry";
import { catalog, wallCandidates, sofaCandidates, diningCandidates, oppositeTV, furniture, reducedFurniture, openShowerCandidates } from "./layout-candidates";
import { placementChecker, doorZones, doorApproaches, doorZoneGroups, mainRegions, local, footprint, usage, backToWindow, isBed } from "./layout-space";
import { groupCirculation, houseCirculation, type CirculationResult } from "./circulation";
import { passageTopology } from "./circulation-topology";
import { kitchenOptions, kitchenIssues } from "./kitchen-layout";
import { compositionScore, livingDiningZoningPenalty, livingDiningZoningPreference } from "./layout-quality";
import { isWallMounted } from "./floor-items";
import { addWallDecor } from "./wall-decor-layout";
export { catalog } from "./layout-candidates";
export interface RoomLayoutResult { roomId: string; grade: "完整" | "减配" | "需调整"; reasons: string[]; checks: number; combinations: number; circulation: CirculationResult }
// 每个房间的放置检查配额；卫浴预留终态淋浴检查，客餐厅预留无餐桌回退比较。
const SEARCH_LIMIT = 5000;
export const searchLimitFor = (type: string) => type === "bathroom" ? 4960 : type === "living_dining" ? 4700 : SEARCH_LIMIT;
// 茶几与沙发正面的净距：先取 400 mm（常用 350–450 mm），放不下再试其他值，最后退回使用区外 600 mm。
const COFFEE_GAPS = [400, 450, 350, 600];
interface Option { quality: number; composition: string[]; items: Furniture[]; missing: string[]; reduced: number; sleepTier: number; core: number; score: number; circulation: CirculationResult; windowFacing: number; bedSize: number; bedFacing: number; bedRank: number }
// options.only：只为该房间生成家具，其他房间保持原样并作为邻居参与通路检查（单房重排使用）。
export function defaultLayout(input: Document, options: { only?: string } = {}) {
  const d = clone(input), issues: string[] = [], results: RoomLayoutResult[] = [], rs = regions(d), reserved = doorZones(d);
  // 推拉门的接近区比禁区宽；按门成组比较，不依赖扁平数组下标对齐。
  const approaches = doorApproaches(d), reservedGroups = doorZoneGroups(d, true);
  const refinable = doorZoneGroups(d, false).flatMap((g, i) => area(g.zones[0]) > area(reservedGroups[i].zones[0]) + 1 ? [g.zones[0]] : []);
  const topology = passageTopology(d, rs), evaluators = new Map(topology.groups.map(g => [g.id, groupCirculation(g)]));
  const preferredPaths = new Map(topology.groups.map(g => [g.id, [...g.portals.flatMap(p => p.zone ? [p.zone] : []), ...evaluators.get(g.id)!.reserve()]]));
  const livingFallbacks = new Map<string, Furniture[][]>();
  const qualities = new Map<string, { missing: string[]; reduced: number; composition: string[] }>();
  const exhaustedRooms = new Set<string>();
  for (const r of rs) {
    if (options.only && r.id !== options.only) continue;
    if (r.parentRoomId) { issues.push(`${r.room.name}：${r.room.type === "enclosed_recess" ? "附属封闭区域，默认留空" : RECESS_NOTE}`); continue; }
    const template = roomTemplate(d,r,rs);
    if (!template) { issues.push(`${r.room.name}：请选择房间用途`); continue; }
    let checks = 0, combinations = 0;
    const group = topology.byRoom.get(r.id)!;
    const neighbors = Object.values(d.furniture).filter(f => contains(group.polygon, f) && !contains(r.polygon, f));
    const checkCirculation = (items: Furniture[]) => evaluators.get(group.id)!.evaluate([...neighbors, ...items]);
    let canPlace = placementChecker(d, r, reserved, group.polygon);
    const paths=(preferredPaths.get(group.id)??[]).map(p=>({polygon:p,box:bounds(p)})),penalties=new WeakMap<Furniture,number>();
    const routePenalty=(f:Furniture)=>{
      const cached=penalties.get(f);if(cached!==undefined)return cached;
      const body=footprint(f),box=bounds(body);
      // 累加为连续分值，保留通用布尔运算（快速路径的浮点噪声会改变同分方案的先后）。
      const value=paths.reduce((sum,p)=>box.maxX<=p.box.minX||box.minX>=p.box.maxX||box.maxY<=p.box.minY||box.minY>=p.box.maxY?sum:sum+area(intersection(body,p.polygon))/1e6,0);
      penalties.set(f,value);return value;
    };
    const preference = roomCompositionPreference(d,r,topology), doorRank = bedDoorRank(d,r,topology), bedOrders = new WeakMap<Furniture, number>();
    // 卧室候选组合的搜索顺序：同床宽档、同样是否床头对窗时，朝向好的床位先试（搜索在首个齐全方案处停止）。
    const hasDoor = topology.doors.some(o => o.sides.some(s => s.roomId === r.id));
    const bedOrder = (items: Furniture[]) => {
      const bed = items.find(isBed);
      if (!bed) return 0;
      let value = bedOrders.get(bed);
      if (value === undefined) {
        const size = catalog.categories.bed.sizes.findIndex(s => s[0] === bed.width && s[1] === bed.depth);
        value = -((Math.max(0, size) + Number(backToWindow(d, r, bed))) * 4 + doorRank(bed));
        bedOrders.set(bed, value);
      }
      return value;
    };
    // 墙饰不算已布置：只挂了画的房间仍要补地面家具，墙饰原样保留。
    const fixed = Object.values(d.furniture).filter(f => !isWallMounted(f) && contains(r.polygon, f));
    // 卫浴保留 40 次终态淋浴检查，避免搜索配额耗尽被误判成空间不足。
    const searchLimit = searchLimitFor(r.room.type);
    const accept = (f: Furniture, others: Furniture[]) => checks < searchLimit && (++checks > 0) && canPlace(f, [...neighbors, ...others]);
    const makeOption = (items: Furniture[], reduced: number, score: number): Option => {
      const missing = template.filter(c => !items.some(f => f.categoryId === c));
      const has = (categories: string[]) => categories.every(c => items.some(f => f.categoryId === c));
      const composition = r.room.type === "kitchen" ? kitchenIssues(items) : diningIssues(r.room.type, items);
      // 客餐厅：分件计分；“餐桌+沙发”高于纯会客组，但孤餐桌不能压过完整会客组。
      const core = r.room.type === "bedroom" ? Number(has(["bed"])) * 2 + Number(has(["wardrobe"])) : r.room.type === "living_dining" ? Number(has(["dining-set"])) * 2 + Number(has(["sofa"])) + Number(has(["coffee-table"])) + Number(has(["tv-cabinet"])) : r.room.type === "bathroom" ? Number(has(["toilet"])) * 2 + Number(has(["washbasin"])) * 2 + Number(has(["shower"])) : template.length - missing.length;
      const penalty = items.reduce((sum, f) => sum + routePenalty(f), 0);
      // 同等功能完整性和通路下先缩衣柜，再降低床的标准档。
      const sleepTier = r.room.type === "bedroom" ? catalog.categories.bed.sizes.findIndex(size => items.some(f => f.categoryId === "bed" && f.width === size[0] && f.depth === size[1])) : 0;
      // 床头对窗按床小一档计：宁可 1500 床避开窗，也不放床头对窗的 1800 床；但不会为避窗把双人床缩成单人床。
      // 沙发靠背、洗手台背面对窗计入 windowFacing，排在核心件之后、质量分之前比较。
      const facing = items.filter(f => backToWindow(d, r, f)), bedFacing = facing.some(isBed) ? 1 : 0;
      // 床与主门的朝向分级（标准 < 垂直 < 门冲床尾 < 床头靠门墙），只在床宽档与床头对窗相同的方案之间比较。
      const bed = r.room.type === "bedroom" ? items.find(isBed) : undefined;
      return { items, missing, reduced, sleepTier: (sleepTier < 0 ? catalog.categories.bed.sizes.length : sleepTier) + bedFacing, windowFacing: facing.filter(f => !isBed(f)).length,
        bedSize: sleepTier, bedFacing, bedRank: bed ? doorRank(bed) : 0,
        composition, quality: compositionScore(d, r, items), score: score - penalty, core, circulation: checkCirculation(items) };
    };
    const solve = (zones: MultiPolygon[], comboLimit = 16): Option => {
      let passCombinations = 0;
      const checker=placementChecker(d,r,zones,group.polygon),fullBedSpace=new WeakMap<Furniture,boolean>();
      canPlace=(f,others)=>{
        if(r.room.type==="bedroom"&&f.categoryId==="bed"&&f.width>1000){
          let full=fullBedSpace.get(f);if(full===undefined){full=usage(f).every(z=>outsideArea(z,group.polygon)<=1);fullBedSpace.set(f,full);}
          if(!full)return false;
        }
        return checker(f,others);
      };
      let best: Option;
      if (fixed.length) {
        // 不为已有用户方案补件或改位；加载和重复调用均不覆盖实例 ID。
        best = makeOption(fixed, 0, 0);
      } else if (["living", "living_dining", "dining"].includes(r.room.type)) {
        const dining = r.room.type === "living" ? [] : diningCandidates(d, rs, r, mainRegions(d, r, zones),item=>accept(item,[]), 12);
        const sofas = r.room.type === "dining" ? [] : sofaCandidates(d, r, accept, zones);
        // 共线墙常被门窗或导入拓扑拆成多段；方向配额不能被同一朝向的墙段占满。
        const direction = (f: Furniture) => Math.round(f.rotation / 5) % 72;
        const directions = [...new Set(sofas.map(c => direction(c.item)))].slice(0, 4);
        const options: Option[] = [];
        // 同一沙发参加不同餐位组合时复用电视柜与茶几实例，让静态与成组几何检查缓存生效。
        const tvCandidates = new Map<Furniture, ReturnType<typeof oppositeTV>>();
        const televisions = (sofa: Furniture) => {
          let list = tvCandidates.get(sofa);
          if (!list) {
            list = oppositeTV(d, sofa, r.room.floorElevation ?? 0, r).filter(c => canPlace(c.item, [...neighbors, sofa]));
            tvCandidates.set(sofa, list);
          }
          return list;
        };
        const tvFrontGap = (sofa: Furniture, tv: Furniture) => {
          const a = sofa.rotation * Math.PI / 180;
          return (tv.x - sofa.x) * (-Math.sin(a)) + (tv.y - sofa.y) * Math.cos(a) - sofa.depth / 2 - tv.depth / 2;
        };
        const coffeePool = new Map<string, { item: Furniture; tier: number; gap: number; shift: number }[]>();
        const sofaIds = new WeakMap<Furniture, number>();
        let nextSofaId = 1;
        const idOf = (f: Furniture) => { let id = sofaIds.get(f); if (!id) { id = nextSofaId++; sofaIds.set(f, id); } return id; };
        const coffeesFor = (sofa: Furniture, tv: Furniture | undefined, maxShift: number) => {
          const key = `${idOf(sofa)}:${tv ? idOf(tv) : 0}`;
          let list = coffeePool.get(key);
          if (!list) {
            const pair = tv ? [...neighbors, sofa, tv] : [...neighbors, sofa], viewing = tv ? tvFrontGap(sofa, tv) : Infinity;
            const raw: { item: Furniture; tier: number; gap: number; shift: number }[] = [];
            for (const gap of COFFEE_GAPS) {
              for (const [tier, size] of catalog.categories["coffee-table"].sizes.entries()) {
                for (const shift of [0, -200, 200, -400, 400, -600, 600]) {
                  const p = local(sofa, shift, sofa.depth / 2 + gap + size[1] / 2);
                  const f = furniture("coffee-table", size, p.x, p.y, sofa.rotation);
                  if (canPlace(f, pair)) raw.push({ item: f, tier, gap, shift });
                }
              }
            }
            // 紧凑开间（约 2.9–3.0 m）优先选与电视柜留足 800 mm 主通道的茶几净距，避免 400 mm 净距卡在 790 mm 导致整组通路失败。
            list = tv
              ? [...raw.filter(c => viewing - c.gap - c.item.depth >= 800 - 1e-6), ...raw.filter(c => viewing - c.gap - c.item.depth < 800 - 1e-6)]
              : raw;
            coffeePool.set(key, list);
          }
          return maxShift >= 600 ? list : list.filter(c => Math.abs(c.shift) <= maxShift);
        };
        // 客餐厅有餐桌候选时只搜有餐桌分支；仅当全部有餐桌方案布局硬失败才回退无餐桌。
        // 先按“能与沙发共置”排序，避免只取到挡通路的中心点耗尽组合配额。
        const diningChoices = !dining.length ? [undefined]
          : r.room.type !== "living_dining" ? dining
          : (() => {
              const ranked = dining.map(table => {
                const sofaHits = sofas.filter(s => canPlace(s.item, [table.item]));
                let tvHits = 0, fullHits = 0, zonedHits = 0;
                for (const s of sofaHits) {
                  const tvs = televisions(s.item).filter(c => canPlace(c.item, [table.item, s.item]));
                  if (!tvs.length) continue;
                  tvHits++;
                  const base = [table.item, s.item, tvs[0].item];
                  if (coffeesFor(s.item, tvs[0].item, 400).some(c => canPlace(c.item, base))) {
                    fullHits++;
                    if (livingDiningZoningPenalty(d, r, base) >= 0) zonedHits++;
                  }
                }
                return { table, passed: Number(checkCirculation([table.item]).layoutPassed), hits: sofaHits.length, tvHits, fullHits, zonedHits, route: routePenalty(table.item) };
              }).sort((a, b) => b.passed - a.passed
                || b.zonedHits - a.zonedHits
                || b.fullHits - a.fullHits
                || b.tvHits - a.tvHits
                || b.hits - a.hits
                || a.route - b.route
                || b.table.score - a.table.score);
              // 完整组优先排序，但几何有解不等于通路有解，不能删除其余餐位。
              return ranked.map(x => x.table).slice(0, 6);
            })();
        const hasDining = (o: Option) => o.items.some(f => f.categoryId === "dining-set");
        const evaluated = new Set<string>();
        const evaluate = (choices: (typeof dining[number] | undefined)[], limit = comboLimit) => {
          for (const table of choices) for (const facing of directions.length ? directions : [undefined]) {
            const key = `${table ? dining.indexOf(table) : -1}:${facing}`;
            if (evaluated.has(key)) continue;
            if (passCombinations >= limit || checks >= searchLimit) break;
            if (table && facing !== undefined && !sofas.some(c => direction(c.item) === facing && canPlace(c.item, [table.item]))) continue;
            evaluated.add(key); passCombinations++; combinations++;
            const base = table && accept(table.item, []) ? [table.item] : [];
            let partial: Option | undefined;
            const groups: { items: Furniture[]; reduced: number; score: number; family: string; quality: number; windowBacked: number }[] = [];
            for (const sofa of sofas.filter(c => direction(c.item) === facing)) {
              if (checks >= searchLimit) break;
              if (!accept(sofa.item, base)) continue;
              const windowBacked = Number(backToWindow(d, r, sofa.item));
              const sofaZone = Math.round((sofa.item.x * Math.cos(sofa.item.rotation * Math.PI / 180) + sofa.item.y * Math.sin(sofa.item.rotation * Math.PI / 180)) / 2200);
              const tvs = televisions(sofa.item).filter(c => accept(c.item, [...base, sofa.item])).slice(0, 2);
              const maxShift = table ? 400 : r.room.type === "living_dining" ? 200 : 0;
              for (const tv of tvs.length ? tvs : [undefined]) {
                const group = tv ? [sofa.item, tv.item] : [sofa.item];
                const orderedCoffees = coffeesFor(sofa.item, tv?.item, maxShift);
                let coffee: Furniture | undefined, coffeeTier = 0;
                for (const c of orderedCoffees) {
                  if (accept(c.item, [...base, ...group])) { coffee = c.item; coffeeTier = c.tier; break; }
                }
                // 沙发与电视柜中轴偏差计入组合分：每偏 500 mm 扣 1 分；同规格档内再按餐厨/厅阳连续分区偏好择优。
                const axis = tv ? Math.abs((tv.item.x - sofa.item.x) * Math.cos(sofa.item.rotation * Math.PI / 180) + (tv.item.y - sofa.item.y) * Math.sin(sofa.item.rotation * Math.PI / 180)) : 0;
                const family = `${sofa.wallId}:${sofaZone}:${sofa.tier}:${tv?.wallId}:${tv?.tier}`, baseScore = sofa.score + (table?.score ?? 0) - axis / 500;
                if (coffee) {
                  const items = [...base, ...group, coffee];
                  groups.push({ family, items, reduced: sofa.tier + (tv?.tier ?? 0) + coffeeTier + (table?.tier ?? 0), score: baseScore + livingDiningZoningPreference(d, r, items), quality: Math.round(compositionScore(d, r, items) * 4) / 4, windowBacked });
                }
                // 窄厅里茶几会截断沙发与电视柜之间的通路；无餐桌分支另留不带茶几的「沙发 + 电视柜」备选。
                if (!coffee || (!table && tv)) {
                  const items = [...base, ...group];
                  groups.push({ family: `${family}:open`, items, reduced: sofa.tier + (tv?.tier ?? 0) + (table?.tier ?? 0), score: baseScore + livingDiningZoningPreference(d, r, items), quality: Math.round(compositionScore(d, r, items) * 4) / 4, windowBacked });
                }
              }
            }
            // 先比较几何成立的功能组完整性与空间分区质量，再分配至多 8 次通路验证。
            // 缺电视柜或客餐分区倒置的前几个大沙发不能耗尽正确分区完整组的验证机会。
            groups.sort((a,b)=>b.items.length-a.items.length||a.windowBacked-b.windowBacked||b.quality-a.quality||a.items.reduce((s,f)=>s+routePenalty(f),0)-b.items.reduce((s,f)=>s+routePenalty(f),0)||a.reduced-b.reduced||b.score-a.score);
            // 相同墙面与区段的大沙发相近位置不能独占终检名额；先为最优规格档（如 2400 沙发 + 1800 电视柜）预留 2 个名额，
            // 避免小电视柜仅因与空房预设走廊带重叠面积略小就占满 8 个名额，再覆盖其余低路径惩罚组合。
            const selected:typeof groups=[],families=new Set<string>();
            // 无餐桌分支给不带茶几的「沙发 + 电视柜」留 2 个终检名额，避免带茶几的组合全部挡路时没有可行会客方案。
            const open=table?[]:groups.filter(g=>g.family.endsWith(":open")&&g.items.some(f=>f.categoryId==="tv-cabinet")).slice(0,2);
            if(groups.length){
              const topLen=groups[0].items.length,topPool=groups.filter(g=>g.items.length===topLen&&!open.includes(g));
              const minReduced=topPool.reduce((m,g)=>Math.min(m,g.reduced),Infinity);
              for(const g of topPool){
                if(g.reduced!==minReduced||families.has(g.family))continue;
                families.add(g.family);selected.push(g);
                if(selected.length===2)break;
              }
            }
            for(const g of groups){if(g.items.length===groups[0].items.length&&!families.has(g.family)&&!open.includes(g)){families.add(g.family);selected.push(g);if(selected.length===8-open.length)break;}}
            selected.push(...open);
            for(const g of groups){if(selected.length===8)break;if(!selected.includes(g))selected.push(g);}
            for (const group of selected) {
              const option = makeOption(group.items, group.reduced, group.score);
              if (!partial || better(option, partial)) partial = option;
              if (partial.circulation.layoutPassed && !partial.missing.length && partial.reduced === 0 && partial.quality >= group.quality) break;
            }
            options.push(partial ?? makeOption(base, table?.tier ?? 0, table?.score ?? 0));
          }
        };
        // 为无餐组的安全回退保留每个朝向一次比较，避免全体餐位挡路时配额已耗尽。
        evaluate(diningChoices, r.room.type === "living_dining" && dining.length ? comboLimit - Math.max(1, directions.length) : comboLimit);
        const hasSofa = (o: Option) => o.items.some(f => f.categoryId === "sofa");
        // 强制保餐桌的前提是“餐桌+沙发”几何成立；不能为了孤餐桌丢掉整组会客。
        // 保留无餐桌会客组供共享区域最终终检回退；局部餐位不能凌驾于整组通路。
        if (r.room.type === "living_dining" && dining.length) {
          if (passCombinations < comboLimit && checks < searchLimit) evaluate([undefined]);
          livingFallbacks.set(r.id, options.filter(o=>!hasDining(o)&&o.circulation.layoutPassed)
            .sort((a,b)=>better(a,b)?-1:better(b,a)?1:0).map(o=>o.items));
        }
        const diningSofaPreferred = r.room.type === "living_dining" && dining.length
          ? (() => {
              const withSofa = options.filter(o => hasDining(o) && hasSofa(o) && o.circulation.layoutPassed);
              const passable = withSofa.filter(o => o.circulation.passed);
              const safe = passable.length ? passable : withSofa;
              const withTv = safe.filter(o => o.items.some(f => f.categoryId === "tv-cabinet"));
              const withCoffee = withTv.filter(o => o.items.some(f => f.categoryId === "coffee-table"));
              const pool = withCoffee.length ? withCoffee : withTv.length ? withTv : safe;
              const passed = pool.filter(o => o.circulation.passed);
              return passed.length ? passed : pool;
            })()
          : [];
        // 带餐桌的方案凑不齐电视柜时，完整会客组（沙发 + 电视柜 + 茶几）优先于「餐桌 + 半套会客组」。
        const complete = (o: Option) => ["sofa", "tv-cabinet", "coffee-table"].every(c => o.items.some(f => f.categoryId === c));
        const fullGroups = options.filter(o => complete(o) && o.circulation.layoutPassed);
        // 放不下「餐桌 + 沙发」也凑不齐完整会客组时，会客组（「沙发 + 电视柜」或「沙发 + 茶几」）优先于孤立餐桌（会客是客餐厅的基本功能）。
        const watching = options.filter(o => ["sofa", "tv-cabinet"].every(c => o.items.some(f => f.categoryId === c)) && o.circulation.layoutPassed);
        const seating = options.filter(o => hasSofa(o) && o.items.some(f => f.categoryId === "coffee-table") && o.circulation.layoutPassed);
        const sofaOnly = options.filter(o => hasSofa(o) && o.circulation.layoutPassed);
        const viable = diningSofaPreferred.length && (diningSofaPreferred.some(o => o.items.some(f => f.categoryId === "tv-cabinet")) || !fullGroups.length)
          ? diningSofaPreferred
          : fullGroups.length ? fullGroups
          : watching.length ? watching
          : seating.length ? seating
          : sofaOnly.length ? sofaOnly
          : (options.some(o => o.items.length) ? options.filter(o => o.items.length) : options);
        best = viable.length ? viable.reduce((a, b) => better(b, a) ? b : a) : makeOption([], 0, -Infinity);
      } else {
        // 床等锚点换位后重试附属靠墙件，最多回退两层；全部检查共享房间配额。
        let saved: Option | undefined;
        if (r.room.type === "kitchen") for (const run of kitchenOptions(d, r, accept)) {
          if (passCombinations >= comboLimit || checks >= searchLimit) break;
          passCombinations++; combinations++;
          const option = makeOption(run.items, run.reduced, run.score);
          if (!saved || better(option, saved)) saved = option;
        }
        if (!saved?.circulation.layoutPassed || saved.missing.length) {
          const lists = template.map(c => wallCandidates(d, r, c, c === "bed" ? 60 : 40, f => accept(f, []), zones, c === "washing-machine" ? 0 : Infinity));
          for(const state of roomOptions(lists,accept,r.room.type === "bathroom" ? "shower" : undefined,routePenalty,r.room.type === "bedroom" ? "bed" : undefined,r.room.type === "bedroom" && hasDoor ? bedOrder : undefined).slice(0,Math.max(0,comboLimit-passCombinations))){
            passCombinations++; combinations++;const option=makeOption(state.items,state.reduced,state.score);
            if(!saved||better(option,saved))saved=option;
            // 当前池已放齐所有可用类别且均为首档时，继续比较无法补齐空池类别。
            // 卫浴及时结束本阶段，把剩余预算留给推拉门旁的既定回退。
            const exhaustedCategories = r.room.type === "bathroom" && saved.missing.every(c => !lists[template.indexOf(c)].length);
            if(saved.circulation.layoutPassed&&!saved.reduced&&(!saved.missing.length||exhaustedCategories))break;
          }
        }
        best = saved ?? makeOption([], 0, -Infinity);
      }
      return best;
    };
    // 缺件或通路不合格时，用剩余配额扩展推拉门旁候选；家具齐全也可能挡路。
    // 厨房使用真实门扇/中央通道禁区，让推拉门两侧的连续台面直接参选。
    // 整门宽的接近区不是门扇扫掠区；仍须通过使用面与完整通路终检。
    let best = solve(r.room.type === "kitchen" ? reserved : approaches);
    const hasReducedCore = (o: Option) => o.items.some(f => reducedFurniture(f) && template.includes(f.categoryId));
    const coreComplete = !best.missing.length && best.circulation.layoutPassed;
    if (!fixed.length && (!coreComplete || hasReducedCore(best)) && checks < searchLimit && refinable.some(zone => overlapArea(zone, r.polygon) > 1)) {
      const refined = solve(reserved, 12);
      // 扩池不能丢掉已验证的核心类别；首轮已齐全合格时，二轮必须实质改善规格或质量指标，不能仅为连续微差侵占宽门接近区。
      const upgraded = !coreComplete
        || refined.missing.length < best.missing.length
        || refined.reduced < best.reduced
        || Number(hasReducedCore(refined)) < Number(hasReducedCore(best))
        || Math.round(refined.quality * 4) > Math.round(best.quality * 4)
        || refined.windowFacing < best.windowFacing
        || (!best.circulation.passagePassed && refined.circulation.passagePassed);
      if (upgraded && refined.missing.length <= best.missing.length && best.items.every(f => refined.items.some(n => n.categoryId === f.categoryId)) && better(refined, best)) best = refined;
    }
    canPlace = placementChecker(d, r, reserved, group.polygon);
    if(!fixed.length&&r.room.type==="bathroom"&&best.circulation.layoutPassed&&["toilet","washbasin"].every(c=>best.items.some(f=>f.categoryId===c))){
      const items=improveBathroom(d,r,best.items,accept,items=>{const check=checkCirculation(items);return check.layoutPassed&&(!best.circulation.passagePassed||check.passagePassed);},preference,()=>checks<searchLimit);
      if(items!==best.items)best=makeOption(items,best.reduced,best.score);
    }
    // 干湿分离内侧湿区（无洗手台模板）在独立淋浴房放不下时，同样回退尝试开放式淋浴区。
    if(!fixed.length&&r.room.type==="bathroom"&&best.circulation.layoutPassed&&template.includes("shower")&&!template.includes("washbasin")&&best.items.some(f=>f.categoryId==="toilet")&&!best.items.some(f=>f.categoryId==="shower")){
      for(const item of openShowerCandidates(d,r,f=>accept(f,best.items))){
        if(checks>=searchLimit)break;
        combinations++;
        const option=makeOption([...best.items,item],best.reduced,best.score);
        if(option.circulation.layoutPassed&&(!best.circulation.passagePassed||option.circulation.passagePassed)){best=option;break;}
      }
    }
    const coreExhausted = checks >= searchLimit;
    if(!fixed.length&&!best.missing.length&&best.circulation.layoutPassed){
      const entry=topology.entry&&topology.entry.sides[0]?{roomId:topology.entry.sides[0].roomId,center:topology.entry.center}:undefined;
      const items=optionalFurniture(d,r,best.items,accept,items=>{const check=checkCirculation(items);return check.layoutPassed&&(!best.circulation.passagePassed||check.passagePassed);},preference,entry,doorRank);
      if(items.some((f,i)=>f!==best.items[i]))best=makeOption(items,best.reduced,best.score);
    }
    // 首档在常规与推拉门扩池均失败后再试登记的紧凑规格；不放宽任何硬约束。
    if(!fixed.length&&best.missing.includes("washing-machine")){
      const candidates=wallCandidates(d,r,"washing-machine",40,f=>accept(f,best.items),reserved).filter(c=>c.tier>0);
      let compactTries=0;
      for(const candidate of candidates){
        if(compactTries>=8||checks>=searchLimit)break;
        if(!accept(candidate.item,best.items))continue;
        compactTries++; combinations++;
        const option=makeOption([...best.items,candidate.item],best.reduced+candidate.tier,best.score);
        if(option.circulation.layoutPassed&&(!best.circulation.passagePassed||option.circulation.passagePassed)){best=option;break;}
      }
    }
    const requirements = roomRequirements(d, r, best.items, (f, others) => { checks++; return canPlace(f, [...neighbors, ...others]); }, rs);
    best.missing = requirements.missing;
    // 减配只统计模板核心件；optional 小规格冰箱等不把整房打成减配。
    const smaller = best.items.some(f => reducedFurniture(f) && template.includes(f.categoryId));
    best.reduced=Number(smaller || requirements.omitted.length > 0);
    const reasons = [...requirements.reasons, ...best.missing.map(c => `${catalog.categories[c].label} 未找到可用标准位置`), ...best.composition];
    qualities.set(r.id, { missing: best.missing, reduced: best.reduced, composition: best.composition });
    if (smaller) reasons.push("部分家具已使用较小标准规格");
    if (coreExhausted || best.missing.length && checks >= searchLimit) {
      exhaustedRooms.add(r.id);
      reasons.push("已达到本房间搜索配额，保留当前方案");
    }
    const grade = best.missing.length || !best.circulation.passed ? "需调整" : best.reduced ? "减配" : "完整";
    if (!fixed.length) best.items.forEach((f, index) => { let id = `auto-${r.id}-${index}`; while (d.furniture[id]) id += "-new"; d.furniture[id] = f; });
    results.push({ roomId: r.id, grade, reasons, checks, combinations, circulation: best.circulation });
  }
  // 共享组必须在其它房间布置后再验证餐位；局部合格不能替代整组使用通路。
  for(const r of rs.filter(r=>!r.parentRoomId&&r.room.type==="living_dining"&&(!options.only||r.id===options.only))){
    if(Object.values(input.furniture).some(f=>!isWallMounted(f)&&contains(r.polygon,f)))continue;
    const result=results.find(v=>v.roomId===r.id);if(!result)continue;
    const group=topology.byRoom.get(r.id)!,evaluator=evaluators.get(group.id)!;
    const entries=Object.entries(d.furniture).filter(([,f])=>!isWallMounted(f)&&contains(group.polygon,f));
    if(evaluator.evaluate(entries.map(([,f])=>f)).layoutPassed)continue;
    const table=entries.find(([,f])=>f.categoryId==="dining-set"&&contains(r.polygon,f));if(!table)continue;
    const others=entries.filter(([id])=>id!==table[0]).map(([,f])=>f);
    const check=placementChecker(d,r,reserved,group.polygon);
    // 按现有餐组规格重找位置：双座回退的餐位不能换回放不下的四座。
    const candidates=diningCandidates(d,rs,r,mainRegions(d,r,reserved),f=>result.checks<SEARCH_LIMIT&&++result.checks>0&&check(f,others),12,reducedFurniture(table[1])?1:0);
    // 至多 12 次整组终检。找不到合法餐位时仅在移除餐桌确实恢复通路后回退。
    const replacement=candidates.find(c=>evaluator.evaluate([...others,c.item]).layoutPassed);
    if(replacement)d.furniture[table[0]]=replacement.item;
    else {
      const adjacent=others.filter(f=>!contains(r.polygon,f));
      const fallback=livingFallbacks.get(r.id)?.find(items=>items.every(f=>result.checks<SEARCH_LIMIT&&++result.checks>0&&check(f,[...adjacent,...items.filter(o=>o!==f)]))&&evaluator.evaluate([...adjacent,...items]).layoutPassed);
      if(fallback){
        for(const [id,f] of entries)if(contains(r.polygon,f))delete d.furniture[id];
        fallback.forEach((f,i)=>{let id=`auto-${r.id}-${i}`;while(d.furniture[id])id+="-new";d.furniture[id]=f;});
      }else if(evaluator.evaluate(others).layoutPassed)delete d.furniture[table[0]];
      else continue;
    }
    const items=Object.values(d.furniture).filter(f=>contains(r.polygon,f));
    const requirements=roomRequirements(d,r,items,undefined,rs),template=roomTemplate(d,r,rs)!;
    const smaller=items.some(f=>template.includes(f.categoryId)&&reducedFurniture(f));
    const issues=diningIssues(r.room.type,items);
    qualities.set(r.id,{missing:requirements.missing,reduced:Number(smaller),composition:issues});
    result.reasons=[...requirements.reasons,...requirements.missing.map(c=>`${catalog.categories[c].label} 未找到可用标准位置`),...issues,...(smaller?["部分家具已使用较小标准规格"]:[])];
    if(exhaustedRooms.has(r.id)||requirements.missing.length&&result.checks>=SEARCH_LIMIT)result.reasons.push("已达到本房间搜索配额，保留当前方案");
  }
  // 四座餐组在逐房搜索中放不下的客餐厅/餐厅：全部房间就位后，在不移动任何已放家具的前提下
  // 补一组登记的双座规格，给出可用餐位。四座是餐区核心容量，双座不能代替其通过验收，
  // 房间仍为「需调整」并说明原因。只在整组使用通路仍然合格、房间通行不变差时采用，
  // 不会挤占后放房间（共享通路的卧室等已在场）。
  for(const r of rs.filter(r=>!r.parentRoomId&&["living_dining","dining"].includes(r.room.type)&&(!options.only||r.id===options.only))){
    if(Object.values(input.furniture).some(f=>!isWallMounted(f)&&contains(r.polygon,f)))continue;
    const result=results.find(v=>v.roomId===r.id);if(!result)continue;
    const inRoom=Object.values(d.furniture).filter(f=>contains(r.polygon,f));
    if(inRoom.some(f=>f.categoryId==="dining-set"))continue;
    const group=topology.byRoom.get(r.id)!,evaluator=evaluators.get(group.id)!;
    const others=Object.values(d.furniture).filter(f=>contains(group.polygon,f));
    const before=evaluator.evaluate(others);if(!before.layoutPassed)continue;
    const check=placementChecker(d,r,reserved,group.polygon),limit=searchLimitFor(r.room.type);
    const candidates=diningCandidates(d,rs,r,mainRegions(d,r,reserved),f=>result.checks<limit&&++result.checks>0&&check(f,others),12,1);
    // 沙发到电视柜之间是观看区，餐组不能横在中间。
    const sofa=inRoom.find(f=>f.categoryId==="sofa"),tv=inRoom.find(f=>f.categoryId==="tv-cabinet");
    const viewing=sofa&&tv?box((sofa.x+tv.x)/2,(sofa.y+tv.y)/2,sofa.width,Math.hypot(tv.x-sofa.x,tv.y-sofa.y),sofa.rotation):undefined;
    const table=candidates.find(c=>{
      if(viewing&&overlapArea(footprint(c.item),viewing)>1e4)return false;
      const after=evaluator.evaluate([...others,c.item]);return after.layoutPassed&&(!before.passagePassed||after.passagePassed);
    });
    if(!table)continue;
    let id=`auto-${r.id}-dining`;while(d.furniture[id])id+="-new";
    d.furniture[id]=table.item;
    const items=[...inRoom,table.item],requirements=roomRequirements(d,r,items,undefined,rs),template=roomTemplate(d,r,rs)!;
    const smaller=items.some(f=>template.includes(f.categoryId)&&reducedFurniture(f)),prior=qualities.get(r.id);
    const composition=[...(prior?.composition??[]),...diningIssues(r.room.type,items)];
    qualities.set(r.id,{missing:requirements.missing,reduced:Number(smaller),composition});
    result.reasons=[...requirements.reasons,...requirements.missing.map(c=>`${catalog.categories[c].label} 未找到可用标准位置`),...composition,...(smaller?["部分家具已使用较小标准规格"]:[])];
    if(exhaustedRooms.has(r.id)||requirements.missing.length&&result.checks>=limit)result.reasons.push("已达到本房间搜索配额，保留当前方案");
  }
  // 后放房间也可能改变共享通路；整户家具齐备后统一终检，不能沿用中间成功结果。
  const finalChecks = new Map(topology.groups.map(group => [group.id, evaluators.get(group.id)!.evaluate(Object.values(d.furniture).filter(f => contains(group.polygon, f)))]));
  const house = houseCirculation(d, topology, finalChecks);
  for (const result of results) {
    const quality = qualities.get(result.roomId)!, check = finalChecks.get(topology.byRoom.get(result.roomId)!.id)!;
    result.circulation = check; result.reasons.push(...check.reasons);
    if (house.unreachableRooms.includes(result.roomId)) result.reasons.push("无法从推定入户门到达此房间");
    result.grade = quality.missing.length || quality.composition.length || !check.passed || house.unreachableRooms.includes(result.roomId) ? "需调整" : quality.reduced ? "减配" : "完整";
    const name = rs.find(r => r.id === result.roomId)!.room.name;
    issues.push(`${name}：${result.grade}${result.reasons.length ? `；${result.reasons.join("；")}` : ""}`);
  }
  issues.push(...house.notes, house.entryReason);
  addWallDecor(d, rs, Object.values(input.furniture), options.only);
  return { document: d, issues, results, house };
}
// 四座是餐区核心容量：自动放置的餐组只有双座时，生成与重载都判为「需调整」，不能以减配通过。
export function diningIssues(type: string, items: Furniture[]): string[] {
  if (!["living_dining", "dining"].includes(type)) return [];
  const tables = items.filter(f => f.categoryId === "dining-set");
  return tables.length && tables.every(f => reducedFurniture(f)) ? ["餐桌椅组仅能放下双座，四座餐区容量不足"] : [];
}
function better(a: Option, b: Option): boolean {
  // 完整使用空间不满足时仍优先保留房间间可达性，不能为多放一件堵断阳台等后续房间。
  // 质量分（居中、床头柜空间、衣柜占墙、茶几距离、电视中轴）排在功能完整之后、床尺寸档之前；按 0.25 分取整，避免微小差异压过尺寸档。
  const q = (o: Option) => Math.round(o.quality * 4) / 4;
  const left = [Number(a.circulation.layoutPassed), Number(a.circulation.passagePassed), a.core, -a.composition.length, -a.windowFacing, q(a), -a.sleepTier, -a.missing.length - a.reduced, a.score];
  const right = [Number(b.circulation.layoutPassed), Number(b.circulation.passagePassed), b.core, -b.composition.length, -b.windowFacing, q(b), -b.sleepTier, -b.missing.length - b.reduced, b.score];
  // 床的朝向排在通路、核心件、避窗之后，质量分之前；但只比较同床宽档、同样是否床头对窗的方案，不为朝向缩床或让床头对窗。
  for (let i = 0; i < left.length; i++) {
    if (i === 5 && a.bedRank !== b.bedRank && a.bedSize === b.bedSize && a.bedFacing === b.bedFacing) return a.bedRank < b.bedRank;
    if (left[i] !== right[i]) return left[i] > right[i];
  }
  return false;
}
