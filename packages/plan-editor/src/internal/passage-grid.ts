import { isOpenShower } from "./shower";
import { clearsFloor } from "./floor-items";
import type { Furniture, Point } from "./model";
import { bounds, contains, distance, wallPolygon, type MultiPolygon } from "./geometry";
export interface GridResult { seen: Uint8Array; indices: number[]; parents: Int32Array }
// 连线的扫掠圆必须保持净空，不能只检查网格端点或离散采样点。
function segmentClearance(a: Point, b: Point, c: Point, d: Point): number {
  const dx=b.x-a.x,dy=b.y-a.y,ex=d.x-c.x,ey=d.y-c.y,den=dx*ey-dy*ex;
  if(Math.abs(den)>1e-9){const t=((c.x-a.x)*ey-(c.y-a.y)*ex)/den,u=((c.x-a.x)*dy-(c.y-a.y)*dx)/den;if(t>=0&&t<=1&&u>=0&&u<=1)return 0;}
  const toSegment=(p:Point,q:Point,r:Point)=>{const x=r.x-q.x,y=r.y-q.y,t=Math.max(0,Math.min(1,((p.x-q.x)*x+(p.y-q.y)*y)/(x*x+y*y||1)));return (p.x-q.x-t*x)**2+(p.y-q.y-t*y)**2;};
  return Math.min(toSegment(a,c,d),toSegment(b,c,d),toSegment(c,a,b),toSegment(d,a,b));
}
// 同一开放组共享静态地面。动态家具只更新附近格子，避免每次遍历全网格 × 全家具。
// shift 以格宽为单位平移格心（0 或 0.5）；上层在判为不通时用平移网格重试，消除对齐偏差。
export function passageGrid(polygon: MultiPolygon, targets: Point[], shift: { x: number; y: number } = { x: 0, y: 0 }) {
  const b = bounds(polygon), width = b.maxX - b.minX, depth = b.maxY - b.minY;
  let cell = Math.max(100, Math.sqrt(width * depth / 20000));
  while (Math.ceil(width / cell) * Math.ceil(depth / cell) > 20000) cell *= 1.01;
  const cols = Math.ceil(width / cell), rows = Math.ceil(depth / cell), count = cols * rows;
  const edges = polygon.flat().flatMap(ring => ring.map(([x, y], i) => {
    const [endX, endY] = ring[(i + 1) % ring.length], dx = endX - x, dy = endY - y;
    return { x, y, dx, dy, length: dx * dx + dy * dy };
  }));
  const boundaryDistance = (p: Point) => {
    let result = Infinity;
    for (const e of edges) {
      const t = Math.max(0, Math.min(1, ((p.x - e.x) * e.dx + (p.y - e.y) * e.dy) / (e.length || 1)));
      const x = p.x - e.x - t * e.dx, y = p.y - e.y - t * e.dy;
      result = Math.min(result, x * x + y * y);
    }
    return result;
  };
  const groundSegment = (a:Point,b:Point) => {
    let result=Infinity;
    for(const e of edges)result=Math.min(result,segmentClearance(a,b,{x:e.x,y:e.y},{x:e.x+e.dx,y:e.y+e.dy}));
    return result;
  };
  // 仅缓存静态相邻格边；动态家具仍逐次检查。
  const links=new Float64Array(count*2).fill(-1);
  const point = (i: number) => i >= count ? targets[i-count] : ({ x: b.minX + (i % cols + .5 + shift.x) * cell, y: b.minY + (Math.floor(i / cols) + .5 + shift.y) * cell });
  const nodeCount = count + targets.length, ground = new Float64Array(nodeCount);
  for (let i = 0; i < nodeCount; i++) { const p = point(i); ground[i] = contains(polygon, p) ? boundaryDistance(p) : -1; }
  const range = (extent: ReturnType<typeof bounds>) => ({
    x0: Math.max(0, Math.floor((extent.minX - b.minX) / cell - .5 - shift.x)),
    x1: Math.min(cols - 1, Math.ceil((extent.maxX - b.minX) / cell - .5 - shift.x)),
    y0: Math.max(0, Math.floor((extent.minY - b.minY) / cell - .5 - shift.y)),
    y1: Math.min(rows - 1, Math.ceil((extent.maxY - b.minY) / cell - .5 - shift.y)),
  });
  const nearby = targets.map(p => {
    const limits = range({ minX: p.x - 800, minY: p.y - 800, maxX: p.x + 800, maxY: p.y + 800 }), indices: number[] = [];
    for (let y = limits.y0; y <= limits.y1; y++) for (let x = limits.x0; x <= limits.x1; x++) {
      const i = y * cols + x; if (ground[i] >= 0 && distance(point(i), p) <= 800) indices.push(i);
    }
    return indices.sort((a, b) => distance(point(a), p) - distance(point(b), p));
  });
  function evaluate(furniture: Furniture[]) {
    const clearance = ground.slice(), bodies = furniture.filter(f=>!isOpenShower(f)&&!clearsFloor(f)).map(f => ({ ...f, cos: Math.cos(f.rotation * Math.PI / 180), sin: Math.sin(f.rotation * Math.PI / 180) }));
    type Body = typeof bodies[number];
    const bodyDistance = (p: Point, f: Body) => {
      const dx = p.x - f.x, dy = p.y - f.y, x = Math.abs(dx * f.cos + dy * f.sin) - f.width / 2, y = Math.abs(-dx * f.sin + dy * f.cos) - f.depth / 2;
      return x <= 0 && y <= 0 ? -1 : Math.max(0, x) ** 2 + Math.max(0, y) ** 2;
    };
    const margin = 400 + cell / 2;
    for (const f of bodies) {
      const dx = (Math.abs(f.cos) * f.width + Math.abs(f.sin) * f.depth) / 2 + margin, dy = (Math.abs(f.sin) * f.width + Math.abs(f.cos) * f.depth) / 2 + margin;
      const limits = range({ minX: f.x - dx, maxX: f.x + dx, minY: f.y - dy, maxY: f.y + dy });
      for (let y = limits.y0; y <= limits.y1; y++) for (let x = limits.x0; x <= limits.x1; x++) {
        const i = y * cols + x; if (clearance[i] >= 0) clearance[i] = Math.min(clearance[i], bodyDistance(point(i), f));
      }
    }
    // 入口保留真实坐标，避免恰好位于格点之间的达标通道被离散网格漏掉。
    for (let i=count;i<nodeCount;i++) if(clearance[i]>=0) for(const f of bodies) clearance[i]=Math.min(clearance[i],bodyDistance(point(i),f));
    const clearSegment=(a:Point,b:Point,radius:number,groundClearance?:number)=>{
      const squared=radius**2;
      if((groundClearance??groundSegment(a,b))<squared)return false;
      for(const f of bodies){
        const local=(p:Point)=>({x:(p.x-f.x)*f.cos+(p.y-f.y)*f.sin,y:-(p.x-f.x)*f.sin+(p.y-f.y)*f.cos});
        const p=local(a),q=local(b),w=f.width/2,h=f.depth/2;
        if(Math.min(p.x,q.x)>w+radius||Math.max(p.x,q.x)<-w-radius||Math.min(p.y,q.y)>h+radius||Math.max(p.y,q.y)<-h-radius)continue;
        if(bodyDistance(a,f)<squared||bodyDistance(b,f)<squared)return false;
        const corners=[{x:-w,y:-h},{x:w,y:-h},{x:w,y:h},{x:-w,y:h}];
        if(corners.some((v,i)=>segmentClearance(p,q,v,corners[(i+1)%4])<squared))return false;
      }
      return true;
    };
    function flood(radius: number, connectTargets = true): GridResult {
      const safe=radius**2, fast=(radius+cell/2)**2;
      const indices=targets.map((p,index)=>connectTargets ? (clearance[count+index]>=safe?count+index:-1) : nearby[index].find(i=>clearance[i]>=safe&&clearSegment(p,point(i),radius))??-1);
      const connectors=new Map<number,number[]>(), targetNeighbors=targets.map((p,index)=>{
        if(!connectTargets||indices[index]<0)return [];
        const i=nearby[index].find(i=>clearance[i]>=safe&&clearSegment(p,point(i),radius));
        if(i===undefined)return [];
        connectors.set(i,[...(connectors.get(i)??[]),count+index]);return [i];
      });
      const connected=(i:number,j:number)=>{
        if(Math.min(clearance[i],clearance[j])>=fast)return true;
        const key=Math.min(i,j)*2+Number(Math.abs(i-j)===cols);
        if(links[key]<0)links[key]=groundSegment(point(i),point(j));
        return clearSegment(point(i),point(j),radius,links[key]);
      };
      const seen = new Uint8Array(nodeCount), parents = new Int32Array(nodeCount).fill(-1), queue = new Int32Array(nodeCount);
      let size = 0;
      if (indices[0] != null && indices[0] >= 0) { queue[size++] = indices[0]; seen[indices[0]] = 1; }
      // 热循环不分配闭包与数组；邻格顺序保持上、下、左、右，结果与原实现一致。
      const step = (i: number, j: number) => { if (j >= 0 && j < count && !seen[j] && clearance[j] >= safe && connected(i, j)) { seen[j] = 1; parents[j] = i; queue[size++] = j; } };
      for (let head = 0; head < size; head++) {
        const i = queue[head];
        if(i>=count){
          for(const j of targetNeighbors[i-count])if(!seen[j]){seen[j]=1;parents[j]=i;queue[size++]=j;}
          // 入口之间只接入扫掠圆全程合法的线段；不缩小 500/800 mm 净宽，不跨墙、孔洞或家具。
          for(const j of indices)if(j>=0&&!seen[j]&&clearSegment(point(i),point(j),radius)){seen[j]=1;parents[j]=i;queue[size++]=j;}
        }else{
          const column = i % cols;
          step(i, i - cols); step(i, i + cols);
          if (column > 0) step(i, i - 1);
          if (column < cols - 1) step(i, i + 1);
          const extra = connectors.get(i);
          if (extra) for(const j of extra)if(!seen[j]){seen[j]=1;parents[j]=i;queue[size++]=j;}
        }
      }
      return { seen, indices, parents };
    }
    return { flood };
  }
  const reaches = (seen: Uint8Array, zone: MultiPolygon) => {
    const limits = range(bounds(zone));
    for (let y = limits.y0; y <= limits.y1; y++) for (let x = limits.x0; x <= limits.x1; x++) {
      const i = y * cols + x; if (seen[i] && contains(zone, point(i))) return true;
    }
    return false;
  };
  const reserve = (targetIndices?: number[]) => {
    if (targets.length < 2) return [];
    const state=evaluate([]), original=state.flood(400,false);
    // 已有网格路径保持原偏好；只有网格漏掉连接时才补充连续几何路径。
    const empty=original.indices.every(i=>i>=0&&original.seen[i])?original:state.flood(400), segments: MultiPolygon[] = [];
    for (const start of (targetIndices ?? empty.indices.map((_, i) => i)).filter(i => i > 0).map(i => empty.indices[i])) {
      if (start < 0 || !empty.seen[start]) continue;
      let end = start, current = start, direction = 0;
      while (empty.parents[current] >= 0) {
        const next = empty.parents[current], step = next - current;
        if (direction && (step !== direction || current >= count || next >= count || end >= count)) { segments.push(wallPolygon(point(end), point(current), 800)); end = current; }
        direction = step; current = next;
      }
      if (end !== current) segments.push(wallPolygon(point(end), point(current), 800));
    }
    return segments;
  };
  return { count, cell, evaluate, reaches, reserve };
}
