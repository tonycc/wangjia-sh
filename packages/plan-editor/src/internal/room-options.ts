// 有界前缀比较：每层最多保留 16 组，每个前缀最多 8 个合法附属候选。
// 保留不同锚点墙面和尺寸档，避免一个马桶位置耗尽整间卫浴的最终比较配额。
import type { Furniture } from "./model";
import type { Candidate } from "./layout-candidates";
interface Prefix { items:Furniture[]; reduced:number; score:number; family:string; attachment?:string; penalty:number }
export function roomOptions(lists:Candidate[][],accept:(f:Furniture,others:Furniture[])=>boolean, optionalCategory?:string, penalty:(f:Furniture)=>number=()=>0, anchorCategory?:string, preference:(items:Furniture[])=>number=()=>0):Prefix[]{
  let states:Prefix[]=[{items:[],reduced:0,score:0,family:"",penalty:0}];
  // 卫浴两件必需项优先于独立淋浴，三件齐全仍获得最高分。
  const coreCount=(state:Prefix)=>state.items.reduce((sum,f)=>sum+((optionalCategory && f.categoryId!==optionalCategory) || f.categoryId===anchorCategory?2:1),0);
  const ranked=(list:Prefix[])=>list.sort((a,b)=>coreCount(b)-coreCount(a)||preference(b.items)-preference(a.items)||a.penalty-b.penalty||a.reduced-b.reduced||b.score-a.score);
  for(let index=0;index<lists.length;index++){
    const next:Prefix[]=[];
    for(const state of states){
      const valid=lists[index].filter(c=>accept(c.item,state.items))
        .sort((a,b)=>penalty(a.item)-penalty(b.item)||a.tier-b.tier||b.score-a.score);
      // 附属件先检查，再按墙面和标准档保留差异，不能被同一大衣柜的八个位置占满。
      const selected:Candidate[]=[],families=new Set<string>();
      for(const c of valid){const key=`${c.wallId}:${c.tier}`;if(!families.has(key)){families.add(key);selected.push(c);}}
      for(const c of valid)if(!selected.includes(c))selected.push(c);
      for(const c of (index===0?valid:selected.slice(0,8))){
        next.push({items:[...state.items,c.item],reduced:state.reduced+c.tier,score:state.score+c.score,
          family:index===0?`${c.wallId}:${c.tier}`:state.family,attachment:index===0?"":`${state.attachment??""}:${c.wallId}`,penalty:state.penalty+penalty(c.item)});
      }
      next.push(state);
    }
    const ordered=ranked(next), bestCount=ordered[0]?coreCount(ordered[0]):0, distinct=new Set<string>(),kept:Prefix[]=[];
    for(const state of ordered)if(coreCount(state)===bestCount&&!distinct.has(state.family)){distinct.add(state.family);kept.push(state);if(kept.length===16)break;}
    // 卧室先保留每种床位，再把剩余额度用于不同衣柜墙面（同墙不同规格随后补位），先覆盖较大床的完整替代组合，不能让缺衣柜的前缀占掉补位。
    if(anchorCategory){const alternatives=new Set(kept.map(s=>`${s.family}:${s.attachment}`));for(const state of ordered.filter(s=>coreCount(s)===bestCount).sort((a,b)=>(b.items.find(f=>f.categoryId===anchorCategory)?.width??0)-(a.items.find(f=>f.categoryId===anchorCategory)?.width??0))){if(kept.length===16)break;const key=`${state.family}:${state.attachment}`;if(!alternatives.has(key)){alternatives.add(key);kept.push(state);}}}
    for(const state of ordered){if(kept.length===16)break;if(!kept.includes(state))kept.push(state);}
    states=kept;
  }
  const options=ranked(states.some(s=>s.items.length)?states.filter(s=>s.items.length):states);
  return options;
}
