// 在已经合格的卫浴上改善相对位置；改善失败或预算耗尽时保留原组合。
import type { Document, Furniture } from "./model";
import type { Region } from "./projection";
import { wallCandidates, furniture, catalog, reducedFurniture, openShowerCandidates } from "./layout-candidates";
import { local } from "./layout-space";
import { roomOptions } from "./room-options";
import { roomRequirements } from "./room-requirements";
export function improveBathroom(d:Document,r:Region,base:Furniture[],accept:(f:Furniture,others:Furniture[])=>boolean,
  passes:(items:Furniture[])=>boolean,preference:(items:Furniture[])=>number,hasBudget:()=>boolean):Furniture[]{
  if(!hasBudget())return base;
  const fixed=base.filter(f=>!["toilet","washbasin","shower"].includes(f.categoryId));
  let evaluations=0;
  const parallelChoices:Furniture[][]=[];
  const hadShower=base.some(f=>f.categoryId==="shower"),reduced=base.filter(reducedFurniture).length;
  // 已经标准三件齐全时无需再扫描并排补位，保留合格结果和剩余预算。
  if(hadShower&&reduced===0)return base;
  // 先为淋浴留位：同墙并排生成马桶与台盆，不能先固定两件再把剩余空间不足当成整房无解。
  parallelPairs: for(const {item:toilet} of wallCandidates(d,r,"toilet",24,f=>accept(f,fixed))){
    for(const size of catalog.categories.washbasin.sizes)for(const side of [-1,1]){
      if(!hasBudget())return base;
      if(evaluations>=4)break parallelPairs;
      const p=local(toilet,side*(toilet.width/2+size[0]/2+50),(size[1]-toilet.depth)/2);
      const basin=furniture("washbasin",size,p.x,p.y,toilet.rotation),pair=[...fixed,toilet,basin];
      if(!accept(toilet,fixed)||!accept(basin,[...fixed,toilet]))continue;
      parallelChoices.push(pair);
      const showers=wallCandidates(d,r,"shower",40,f=>accept(f,pair));
      for(const {item} of showers){
        if(!hasBudget())return base;
        if(evaluations>=4)break parallelPairs;
        if(!accept(item,pair))continue;
        const combined=[...pair,item];
        if(hadShower&&(combined.filter(reducedFurniture).length>reduced||preference(combined)<=preference(base)+.1))continue;
        evaluations++;if(passes(combined))return combined;
      }
    }
  }
  const lists=["toilet","washbasin"].map(c=>wallCandidates(d,r,c,24,f=>accept(f,fixed)));
  const choices=roomOptions(lists,(f,others)=>accept(f,[...fixed,...others]),undefined,()=>0,undefined,preference)
    .filter(o=>o.items.length===2&&(!hadShower||preference(o.items)>preference(base)+.1))
    .sort((a,b)=>preference(b.items)-preference(a.items)||a.reduced-b.reduced||b.score-a.score);
  for(const choice of choices){
    if(evaluations>=6||!hasBudget())break;
    const pair=[...fixed,...choice.items];
    // 仍有标准淋浴位置时必须尝试保留，不能用“位置更好”伪装成空间不足。
    const showers=wallCandidates(d,r,"shower",40,f=>accept(f,pair)).filter(c=>accept(c.item,pair));
    if(showers.length){
      for(const {item} of showers){
        if(evaluations>=6||!hasBudget())break;
        evaluations++;if(passes([...pair,item]))return [...pair,item];
      }
    }
  }
  // 独立淋浴候选未通过时才尝试开放式湿区；优先同墙双件，地面可与使用面、通行共享。
  if(!hadShower)for(const pair of [...parallelChoices,...choices.map(o=>[...fixed,...o.items]),base]){
    if(evaluations>=8||!hasBudget())break;
    const showers=openShowerCandidates(d,r,f=>accept(f,pair));
    for(const item of showers){
      if(evaluations>=8||!hasBudget())break;
      evaluations++;if(passes([...pair,item]))return [...pair,item];
    }
  }
  // 三件组搜索之后才允许改善两件组，避免早返回把可用的淋浴位置遮蔽。
  for(const choice of choices){
    if(evaluations>=8||!hasBudget())break;
    const pair=[...fixed,...choice.items];
    if(preference(pair)<=preference(base)+.1)continue;
    const requirements=roomRequirements(d,r,pair,accept);
    if(!hasBudget())break;
    if(requirements.omitted.includes("shower")){
      evaluations++;if(passes(pair))return pair;
    }
  }
  return base;
}
