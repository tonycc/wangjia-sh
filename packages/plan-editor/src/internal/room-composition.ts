// 功能组的相对关系评分；不依赖房间 ID、屏幕方向或参考图像坐标。
import type { Document, Furniture } from "./model";
import type { Region } from "./projection";
import { distance, projection, lerp, outsideArea } from "./geometry";
import type { PassageTopology } from "./circulation-topology";
import { entrances, local, usage } from "./layout-space";
import { backSupport } from "./layout-quality";

// 床与主门的朝向分级，越小越好：0 床头靠门对面墙、门在床尾斜侧（标准）；1 床头靠门侧墙，进门看到床侧；
// 2 床头靠门对面墙但门正对床尾（门冲床）；3 床头靠在门所在的墙上。主门取连到客厅/过道的门，无门时不分级。
export function bedDoorRank(d:Document,r:Region,topology:PassageTopology):(bed:Furniture)=>number {
  const connected=topology.doors.filter(o=>o.sides.some(s=>s.roomId===r.id));
  const door=connected.find(o=>o.sides.some(s=>s.roomId!==r.id&&["living","living_dining","dining","hallway"].includes(d.rooms[s.roomId]?.type)))??connected[0];
  if(!door)return ()=>0;
  const inside=door.sides.find(s=>s.roomId===r.id)!.point,length=Math.max(1,distance(inside,door.center));
  const n={x:(inside.x-door.center.x)/length,y:(inside.y-door.center.y)/length};
  return bed=>{
    // 床头→床尾方向与进门方向的夹角决定床头所在墙；门中心落在床宽投影内即门正对床尾。
    const a=bed.rotation*Math.PI/180,axis={x:-Math.sin(a),y:Math.cos(a)},c=axis.x*n.x+axis.y*n.y;
    if(Math.abs(c)<.3)return 1;
    if(c>0)return 3;
    return Math.abs((door.center.x-bed.x)*axis.y-(door.center.y-bed.y)*axis.x)<bed.width/2?2:0;
  };
}

export function roomCompositionPreference(d:Document,r:Region,topology:PassageTopology):(items:Furniture[])=>number {
  const connected=topology.doors.filter(o=>o.sides.some(s=>s.roomId===r.id));
  const primary=connected.filter(o=>o.sides.some(s=>s.roomId!==r.id&&["living","living_dining","dining","hallway"].includes(d.rooms[s.roomId]?.type)));
  const doorInfo=primary.length?primary:connected;
  const doors=doorInfo.length?doorInfo.map(o=>o.sides.find(s=>s.roomId===r.id)!.point):entrances(d,r),bedScores=new WeakMap<Furniture,number>();
  const closest=(f:Furniture)=>doors.reduce((best,p)=>distance(f,p)<distance(f,best)?p:best,doors[0]);
  const rank=bedDoorRank(d,r,topology);
  return items=>{
    if(r.room.type==="bedroom"){
      const bed=items.find(f=>f.categoryId==="bed");if(!bed)return 0;
      const cached=bedScores.get(bed);if(cached!==undefined)return cached;
      // 有空间时保留双侧上下床，不为更宽的床无谓贴墙；床头尽量远离入口。
      const both=bed.width>1000&&usage(bed).every(z=>outsideArea(z,r.polygon)<=1);
      const door=doors.length?closest(bed):undefined;
      const head=local(bed,0,-bed.depth/2);
      const underWindow=Object.values(d.openings).some(o=>{
        if(o.kind!=="window")return false;
        const w=d.walls[o.wallId],a=d.nodes[w.a],b=d.nodes[w.b],t=projection(head,a,b);
        return t>=0&&t<=1&&distance(head,lerp(a,b,t))<=w.thickness/2+20
          &&Math.abs(t*distance(a,b)-o.offset)<(o.width+bed.width)/2;
      });
      // 床头墙（扣除门洞）两侧各能放下 450 mm 床头柜时加分，两侧余量越均衡越好。
      const support=backSupport(d,r,bed),left=support?support.offset-bed.width/2-support.free[0]:0,right=support?support.free[1]-support.offset-bed.width/2:0;
      const headWall=support?Number(left>=450)*.75+Number(right>=450)*.75-Math.min(1,Math.abs(left-right)/2000)*Number(left+right>=900):0;
      // 床头墙加分最多 0.09，只在同尺寸床位之间起作用，不改变「先缩衣柜再缩床」的尺寸优先级。
      // 朝向每级扣 0.03，三级合计小于相邻床宽档差 0.1，不为朝向换小床。
      const score=Number(both)*4+bed.width/3000+(door?distance(bed,door)/2000:0)-Number(underWindow)*.35+headWall*.035-rank(bed)*.03;
      bedScores.set(bed,score);return score;
    }
    if(r.room.type==="bathroom"&&doors.length){
      const toilet=items.find(f=>f.categoryId==="toilet"),basin=items.find(f=>f.categoryId==="washbasin");
      if(!toilet)return 0;
      const door=closest(toilet),front=local(toilet,0,1),len=Math.max(1,distance(toilet,door));
      // 马桶靠入口对面的墙，朝向房内；洗手台靠入口便于就近洗手。
      const portal=doorInfo.find(o=>o.sides.some(s=>s.point===door));
      const normal=portal?{x:portal.center.x-door.x,y:portal.center.y-door.y}:{x:door.x-toilet.x,y:door.y-toilet.y};
      const facing=((front.x-toilet.x)*normal.x+(front.y-toilet.y)*normal.y)/Math.max(1,Math.hypot(normal.x,normal.y));
      const washing=basin?Math.max(-1,Math.min(1,(len-distance(basin,closest(basin)))/1000)):0;
      const basinFront=basin?local(basin,0,1):undefined;
      const sideways=basin&&basinFront?1-Math.abs(((basinFront.x-basin.x)*normal.x+(basinFront.y-basin.y)*normal.y)/Math.max(1,Math.hypot(normal.x,normal.y))):0;
      const parallel=basin&&Math.cos((basin.rotation-toilet.rotation)*Math.PI/180)>.999;
      return Number(items.some(f=>f.categoryId==="shower"))*10+Number(parallel)*.2+facing*2+sideways+washing*.25;
    }
    return 0;
  };
}
