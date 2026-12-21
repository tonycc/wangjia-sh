import { diningSeats } from "../internal/dining";
import { isOpenShower } from "../internal/shower";
import type { Furniture } from "../internal/model";
import { furnitureStyle } from "../internal/styles";
// 家具二维符号按真实尺寸（毫米）现算：细节件取固定毫米尺寸，圆形保持正圆，不随家具长宽比拉伸。
// 局部坐标 x∈[0,width]、y∈[0,depth]，y=0 为靠墙背侧；家具本体贴满占地，贴墙后无视觉空隙。
// frame 为不填充的主轮廓（淋浴围挡等需透出底色的外框）。
export type ShapeStyle = "outline" | "frame" | "detail" | "detail-fill" | "wet";
export type Shape =
  | { kind: "rect"; style: ShapeStyle; x: number; y: number; width: number; height: number; radius: number }
  | { kind: "line"; style: ShapeStyle; x1: number; y1: number; x2: number; y2: number }
  | { kind: "circle"; style: ShapeStyle; cx: number; cy: number; r: number }
  | { kind: "ellipse"; style: ShapeStyle; cx: number; cy: number; rx: number; ry: number }
  | { kind: "poly"; style: ShapeStyle; points: [number, number][]; closed: boolean };
const rect = (x: number, y: number, width: number, height: number, radius = 0, style: ShapeStyle = "outline"): Shape => ({ kind: "rect", style, x, y, width, height, radius });
const line = (x1: number, y1: number, x2: number, y2: number, style: ShapeStyle = "detail"): Shape => ({ kind: "line", style, x1, y1, x2, y2 });
const circle = (cx: number, cy: number, r: number, style: ShapeStyle = "detail"): Shape => ({ kind: "circle", style, cx, cy, r });
const ellipse = (cx: number, cy: number, rx: number, ry: number, style: ShapeStyle = "outline"): Shape => ({ kind: "ellipse", style, cx, cy, rx, ry });
const poly = (points: [number, number][], closed = false, style: ShapeStyle = "detail"): Shape => ({ kind: "poly", style, points, closed });
const range = (n: number) => Array.from({ length: n }, (_, i) => i);
// 柜体按门板模数等分：段数取最接近模数的整数，至少一段。
function dividers(w: number, module: number, top: number, bottom: number): Shape[] {
  const n = Math.max(1, Math.round(w / module));
  return range(n - 1).map(i => line(w * (i + 1) / n, top, w * (i + 1) / n, bottom));
}

// 宽 ≥1300 的双人床画两个枕头，单人床一个；被面带翻折线。
export const bedPillows = (width: number): 1 | 2 => width >= 1300 ? 2 : 1;
function bed(w: number, d: number): Shape[] {
  const head = Math.min(100, d * .06), inset = Math.min(80, w * .07), gap = 80, pillows = bedPillows(w);
  const pillowY = head + 60, pillowH = Math.min(360, d * .18), pillowW = (w - 2 * inset - gap * (pillows - 1)) / pillows;
  const side = Math.min(30, w * .03), quiltY = pillowY + pillowH + 100, fold = quiltY + Math.min(320, (d - quiltY) * .3);
  return [
    rect(0, 0, w, d, 20),
    rect(0, 0, w, head, 0, "detail-fill"),
    ...range(pillows).map(i => rect(inset + i * (pillowW + gap), pillowY, pillowW, pillowH, 60, "detail-fill")),
    rect(side, quiltY, w - 2 * side, d - side - quiltY, 40, "detail-fill"),
    line(side, fold, w - side, fold),
  ];
}
// 儿童床在床尾一侧加护栏，与单人床区分。
function kidsBed(w: number, d: number): Shape[] {
  const head = Math.min(100, d * .06), rail = Math.min(50, w * .05);
  return [...bed(w, d), rect(w - rail, head, rail, (d - head) * .55, 0, "detail-fill")];
}

// 软体座具：靠背、扶手为固定毫米厚度，坐垫在扶手之间等分。
function upholstered(w: number, d: number, seats: number, radius: number): Shape[] {
  const back = Math.min(220, d * .24), arm = Math.min(200, w * .13), front = Math.min(40, d * .05), seatW = (w - 2 * arm) / seats;
  return [
    rect(0, 0, w, d, radius + 10),
    ...range(seats).map(i => rect(arm + i * seatW, back, seatW, d - back - front, radius, "detail-fill")),
    rect(0, 0, w, back, radius, "detail-fill"),
    rect(0, 0, arm, d, radius, "detail-fill"),
    rect(w - arm, 0, arm, d, radius, "detail-fill"),
  ];
}
// 坐垫数随宽度：≥2200 三座、≥1300 两座，其余单座。
export const sofaSeats = (width: number): 1 | 2 | 3 => width >= 2200 ? 3 : width >= 1300 ? 2 : 1;
const sofa = (w: number, d: number) => upholstered(w, d, sofaSeats(w), 30);
const loungeChair = (w: number, d: number) => upholstered(w, d, 1, 70);
function chair(w: number, d: number): Shape[] {
  const back = Math.min(100, d * .2);
  return [rect(25, back * .6, w - 50, d - back * .6, 60), rect(0, 0, w, back, 40, "detail-fill")];
}

// 餐椅分列桌子两侧、略插入桌下；座数沿用 diningSeats，与 3D 一致。
function diningSet(w: number, d: number): Shape[] {
  const tableD = Math.min(900, d * .5), tableY = (d - tableD) / 2, inset = Math.min(80, w * .05), tableW = w - 2 * inset;
  const perSide = diningSeats({ width: w }) / 2, chairD = Math.min(500, tableY + 100, d / 2), chairW = Math.min(450, tableW / perSide - 100);
  const chairs = range(perSide).map(i => inset + tableW * (i + .5) / perSide - chairW / 2).flatMap(x => [
    rect(x, 0, chairW, chairD, 40, "detail-fill"), line(x + 20, chairD * .28, x + chairW - 20, chairD * .28),
    rect(x, d - chairD, chairW, chairD, 40, "detail-fill"), line(x + 20, d - chairD * .28, x + chairW - 20, d - chairD * .28),
  ]);
  return [...chairs, rect(inset, tableY, tableW, tableD, 30)];
}
// 台面类：外轮廓加内收边线。
const tableTop = (w: number, d: number, radius = 30, rim = 50) => [rect(0, 0, w, d, radius), rect(rim, rim, w - 2 * rim, d - 2 * rim, Math.max(0, radius - 10), "detail")];
function desk(w: number, d: number): Shape[] {
  return [rect(0, 0, w, d, 20), rect(w * .32, 50, w * .36, 40, 10, "detail-fill"), rect(w * .36, d * .45, w * .28, d * .22, 10, "detail")];
}
function dresser(w: number, d: number): Shape[] {
  const top = d * .62, stool = Math.min(170, (d - top) / 1.4, w * .18);
  return [circle(w / 2, top + stool * .4, stool, "detail-fill"), rect(0, 0, w, top, 20), poly([[w * .3, 0], [w * .3, 60], [w * .7, 60], [w * .7, 0]])];
}
function nightstand(w: number, d: number): Shape[] {
  const m = Math.min(w, d);
  return [rect(0, 0, w, d, 20), circle(w / 2, d / 2, m * .24), circle(w / 2, d / 2, m * .08)];
}
function sideTable(w: number, d: number): Shape[] {
  const m = Math.min(w, d);
  return [circle(w / 2, d / 2, m / 2, "outline"), circle(w / 2, d / 2, m * .12)];
}

// 柜类：低柜画门缝，高柜（储物柜）按 CAD 惯例画对角线。
const cabinet = (module: number) => (w: number, d: number) => [rect(0, 0, w, d, 10), ...dividers(w, module, 0, d)];
function tvCabinet(w: number, d: number): Shape[] {
  return [rect(0, 0, w, d, 10), ...dividers(w, 600, d * .45, d), rect(w * .15, 30, w * .7, Math.min(60, d * .2), 10, "detail-fill")];
}
function storageCabinet(w: number, d: number): Shape[] {
  return [rect(0, 0, w, d, 10), line(0, 0, w, d), line(w, 0, 0, d)];
}
function bookshelf(w: number, d: number): Shape[] {
  return [rect(0, 0, w, d, 10), ...dividers(w, 400, 0, d)];
}
// 衣柜：挂衣杆居中，衣架斜线按 180 mm 间距排布。
function wardrobe(w: number, d: number): Shape[] {
  const hangers = range(Math.max(0, Math.floor((w - 260) / 180) + 1)).map(i => 160 + i * 180);
  return [rect(0, 0, w, d, 10), line(50, d / 2, w - 50, d / 2), ...hangers.map(x => line(x - 45, d * .22, x + 45, d * .78))];
}
// 落地衣帽架：圆底座、立杆与四向挂钩。
function coatRack(w: number, d: number): Shape[] {
  const r = Math.min(w, d) / 2, cx = w / 2, cy = d / 2, hook = r * .55, k = Math.SQRT1_2;
  return [circle(cx, cy, r, "outline"), circle(cx, cy, Math.min(40, r * .15), "detail-fill"),
    ...[[1, 1], [1, -1], [-1, 1], [-1, -1]].map(([sx, sy]) => line(cx + sx * 40 * k, cy + sy * 40 * k, cx + sx * hook * k, cy + sy * hook * k))];
}
function refrigerator(w: number, d: number): Shape[] {
  const door = Math.min(60, d * .1);
  return [rect(0, 0, w, d, 20), line(0, d - door, w, d - door), ...(w >= 800 ? [line(w / 2, d - door, w / 2, d)] : [])];
}

// 厨房：橱柜按 600 mm 模块分门，前沿画台面线。
function kitchenCabinet(w: number, d: number): Shape[] {
  return [rect(0, 0, w, d), ...dividers(w, 600, 0, d - 40), line(0, d - 40, w, d - 40)];
}
// 双眼灶沿长边排布，灶眼为正圆。
function stove(w: number, d: number): Shape[] {
  const horizontal = w >= d, cellW = horizontal ? w / 2 : w, cellD = horizontal ? d : d / 2, r = Math.min(cellW, cellD) * .32;
  return [rect(0, 0, w, d, 20), ...[0, 1].flatMap(i => {
    const cx = horizontal ? cellW * (i + .5) : w / 2, cy = horizontal ? d / 2 : cellD * (i + .5);
    return [circle(cx, cy, r), circle(cx, cy, r * .3)];
  })];
}
function sink(w: number, d: number): Shape[] {
  const bx = Math.min(100, w * .12), top = Math.min(110, d * .2), bottom = d - Math.min(80, d * .14);
  return [rect(0, 0, w, d, 20), rect(bx, top, w - 2 * bx, bottom - top, 50, "wet"), circle(w / 2, (top + bottom) / 2, 22),
    line(w / 2, 30, w / 2, top), line(w / 2, 30, w / 2 + 50, 30)];
}

// 卫浴：洁具本体取实物尺寸居中，占地余量留作使用间距。
function toilet(w: number, d: number): Shape[] {
  const tank = Math.min(220, d * .3), tankW = Math.min(500, w * .8), rx = Math.min(200, w * .3), bowlTop = tank * .7;
  const bottom = Math.min(d, bowlTop + 700), cy = (bowlTop + bottom) / 2, ry = (bottom - bowlTop) / 2;
  return [ellipse(w / 2, cy, rx, ry), ellipse(w / 2, cy + ry * .08, rx * .65, ry * .62, "detail"), rect((w - tankW) / 2, 0, tankW, tank, 30)];
}
function washbasin(w: number, d: number): Shape[] {
  const rx = Math.min(260, w * .32), ry = Math.min(170, d * .32), cy = d * .55;
  return [rect(0, 0, w, d, 20), ellipse(w / 2, cy, rx, ry, "wet"), circle(w / 2, cy, 20), line(w / 2, 30, w / 2, cy - ry)];
}
function vanity(w: number, d: number): Shape[] {
  const bw = Math.min(500, w * .6), top = 60, bottom = d * .66, front = d - Math.min(60, d * .12);
  return [rect(0, 0, w, d, 20), rect((w - bw) / 2, top, bw, bottom - top, 60, "wet"), circle(w / 2, (top + bottom) / 2, 20),
    line(0, front, w, front), ...(w >= 800 ? [line(w / 2, front, w / 2, d)] : [])];
}
function shower(w: number, d: number): Shape[] {
  const m = Math.min(w, d);
  return [rect(0, 0, w, d, 0, "wet"), rect(0, 0, w, d, 0, "frame"), circle(w / 2, d / 2, m * .06), circle(w / 2, d / 2, m * .025)];
}
// 开放湿区用角标和花洒表达，不画实体围挡或淋浴底盘。
function openShower(w: number, d: number): Shape[] {
  const e = Math.min(40, w * .04, d * .04), c = Math.min(w, d) * .16, arm = Math.min(160, d * .16), head = arm + e + 50;
  return [
    poly([[e, e + c], [e, e], [e + c, e]]), poly([[w - e - c, e], [w - e, e], [w - e, e + c]]),
    poly([[w - e, d - e - c], [w - e, d - e], [w - e - c, d - e]]), poly([[e + c, d - e], [e, d - e], [e, d - e - c]]),
    line(w / 2, e, w / 2, e + arm), ellipse(w / 2, head, 100, 50, "detail"), circle(w / 2, d * .62, 40),
    ...[-1, 0, 1].map(k => line(w / 2 + k * 90, head + 70, w / 2 + k * 130, head + 70 + (k ? 110 : 130))),
  ];
}
function washingMachine(w: number, d: number): Shape[] {
  const panel = Math.min(100, d * .15), r = Math.min(w, d - panel) * .38, cy = panel + (d - panel) / 2;
  return [rect(0, 0, w, d, 30), line(0, panel, w, panel), circle(w / 2, cy, r), circle(w / 2, cy, r * .65)];
}

// 地毯：外框带内衬边线，两端短流苏；压在其他家具下方绘制。
function rug(w: number, d: number): Shape[] {
  const fringe = Math.min(40, d * .03), border = Math.min(90, w * .05, d * .05), xs = range(Math.max(1, Math.floor((w - 120) / 150) + 1)).map(i => 60 + i * 150);
  return [rect(0, fringe, w, d - 2 * fringe, 10, "detail-fill"), rect(border, fringe + border, w - 2 * border, d - 2 * fringe - 2 * border, 10, "detail"),
    ...xs.flatMap(x => [line(x, 0, x, fringe), line(x, d - fringe, x, d)])];
}

// 窗帘：建筑平面轨道线 + 波浪褶皱折线。
function curtain(w: number, d: number): Shape[] {
  const steps = Math.max(8, Math.round(w / 100));
  const wave: [number, number][] = range(steps + 1).map(i => {
    const t = i / steps;
    const x = t * w;
    const y = d * 0.5 + Math.sin(t * Math.PI * steps * 0.5) * (d * 0.36);
    return [x, y];
  });
  return [
    rect(0, 0, w, d, 0, "detail-fill"),
    line(0, d * 0.16, w, d * 0.16),
    poly(wave),
  ];
}

// 墙饰：y=0 为贴墙侧，只有几十毫米厚，细节按厚度比例取值，不超出占地。
// 装饰画厚度放不下完整内框，只画两端的内框线，避免与外框粘连成电视的深色窄条。
function wallArt(w: number, d: number): Shape[] {
  const m = Math.min(80, w * .15);
  return [rect(0, 0, w, d), line(m, 0, m, d), line(w - m, 0, w - m, d)];
}
function wallMirror(w: number, d: number): Shape[] {
  const n = Math.max(2, Math.round(w / 150)), lean = Math.min(w / n / 2, d);
  return [rect(0, 0, w, d), ...range(n).map(i => { const x = w * (i + .5) / n; return line(x - lean / 2, d, x + lean / 2, 0); })];
}
// 电视用密排横线画成深色窄条，不另加填充样式（小程序按现有样式表绘制）。
function wallTv(w: number, d: number): Shape[] {
  const n = Math.max(2, Math.ceil(d / 12));
  return [rect(0, 0, w, d), ...range(n - 1).map(i => line(0, d * (i + 1) / n, w, d * (i + 1) / n))];
}
const wallShelf = (w: number, d: number): Shape[] => [rect(0, 0, w, d), ...dividers(w, 250, d * .6, d)];
function wallLamp(w: number, d: number): Shape[] {
  return [poly(range(13).map((i): [number, number] => { const a = Math.PI * i / 12; return [w / 2 - Math.cos(a) * w / 2, Math.sin(a) * d]; }), true, "outline")];
}

// ---- 新增品类 ----
// 圆形物件居中取内切圆，不随占地拉成椭圆。
const center = (w: number, d: number) => ({ cx: w / 2, cy: d / 2, r: Math.min(w, d) / 2 });
function floorLamp(w: number, d: number): Shape[] {
  const { cx, cy, r } = center(w, d);
  return [circle(cx, cy, r, "outline"), circle(cx, cy, r * .55), circle(cx, cy, Math.min(30, r * .15), "detail-fill")];
}
// 绿植：花盆加放射状叶片，叶尖不超出占地。
function plant(w: number, d: number): Shape[] {
  const { cx, cy, r } = center(w, d), leaves = 7;
  return [circle(cx, cy, r * .42, "outline"), ...range(leaves).map(i => {
    const a = Math.PI * 2 * i / leaves - Math.PI / 2, side = .42;
    const at = (radius: number, angle: number): [number, number] => [cx + Math.cos(angle) * radius, cy + Math.sin(angle) * radius];
    return poly([at(r * .12, a), at(r * .62, a - side), at(r * .96, a), at(r * .62, a + side)], true);
  })];
}
// 柜机空调：机身正面（远离墙一侧）画出风口格栅。
function floorAirConditioner(w: number, d: number): Shape[] {
  const inset = Math.min(60, w * .12);
  return [rect(0, 0, w, d, 40), ...[.55, .68, .81].map(t => line(inset, d * t, w - inset, d * t))];
}
function airPurifier(w: number, d: number): Shape[] {
  const r = Math.min(w, d) * .32;
  return [rect(0, 0, w, d, Math.min(w, d) * .3), circle(w / 2, d / 2, r), circle(w / 2, d / 2, r * .45)];
}
// 立式钢琴：琴身靠墙，前方为琴键。
function piano(w: number, d: number): Shape[] {
  const body = d * .58, keysD = Math.min(160, (d - body) * .8), inset = Math.min(80, w * .06), keysW = w - 2 * inset;
  const keys = Math.max(8, Math.round(keysW / 60));
  return [rect(0, 0, w, body, 20), rect(inset, body, keysW, keysD, 10, "detail-fill"),
    ...range(keys - 1).map(i => line(inset + keysW * (i + 1) / keys, body, inset + keysW * (i + 1) / keys, body + keysD))];
}
// 飘窗垫：坐垫靠窗一侧摆两个靠枕。
function bayCushion(w: number, d: number): Shape[] {
  const pillowW = Math.min(450, w * .3), pillowD = Math.min(160, d * .35), m = Math.min(60, w * .05, d * .1);
  return [rect(0, 0, w, d, 40), rect(m, m, pillowW, pillowD, 50, "detail-fill"), rect(w - m - pillowW, m, pillowW, pillowD, 50, "detail-fill")];
}
// 岛台：柜体在后，前方台面挑檐供吧椅。
function kitchenIsland(w: number, d: number): Shape[] {
  const body = d * .68;
  return [rect(0, 0, w, d, 20), line(0, body, w, body), ...dividers(w, 600, 0, body)];
}
function dishwasher(w: number, d: number): Shape[] {
  const front = d - Math.min(50, d * .1), m = Math.min(70, w * .12);
  return [rect(0, 0, w, d, 10), line(0, front, w, front), rect(m, m, w - 2 * m, front - 2 * m, 10),
    line(w / 2, m, w / 2, front - m), line(m, front / 2, w - m, front / 2)];
}
// 浴缸：缸体内壁圆角，龙头在一端，排水口在另一端。
function bathtub(w: number, d: number): Shape[] {
  const rim = Math.min(90, w * .07, d * .14), inner = Math.min(w - 2 * rim, d - 2 * rim);
  return [rect(0, 0, w, d, 40), rect(rim, rim, w - 2 * rim, d - 2 * rim, inner * .4, "wet"),
    rect(Math.max(5, rim * .2), d / 2 - Math.min(40, d * .06), Math.min(50, rim * .7), Math.min(80, d * .12), 10, "detail-fill"),
    circle(w - rim - Math.min(80, w * .06), d / 2, Math.min(25, d * .04))];
}
function treadmill(w: number, d: number): Shape[] {
  const consoleD = Math.min(220, d * .12), rail = Math.min(60, w * .08), belt = Math.min(140, w * .18), rails = consoleD + Math.min(500, d * .28);
  return [rect(0, 0, w, d, 30), rect(0, 0, w, consoleD, 20, "detail-fill"),
    line(rail, consoleD, rail, rails), line(w - rail, consoleD, w - rail, rails),
    rect(belt, consoleD + 40, w - 2 * belt, d - consoleD - 80, 20)];
}
// 电热水器：横置圆柱，俯视为两端带封头线的长条。
function waterHeater(w: number, d: number): Shape[] {
  const cap = Math.min(70, w * .1);
  return [rect(0, 0, w, d, Math.min(d, w) * .45), line(cap, 0, cap, d), line(w - cap, 0, w - cap, d)];
}
function wallAirConditioner(w: number, d: number): Shape[] {
  const inset = Math.min(40, w * .05);
  return [rect(0, 0, w, d, Math.min(30, d * .2)), line(inset, d * .7, w - inset, d * .7), line(inset, d * .85, w - inset, d * .85)];
}

// ---- 款式 ----
// 转角沙发：直排部分靠墙，贵妃位在右侧伸出。
function cornerSofa(w: number, d: number): Shape[] {
  const back = Math.min(220, d * .14, w * .1), arm = Math.min(200, w * .08), front = Math.min(40, d * .03);
  const rowD = Math.min(950, d * .58), chaiseW = Math.min(950, w * .38), seats = Math.max(1, Math.min(3, Math.round((w - chaiseW - arm) / 700)));
  const seatW = (w - chaiseW - arm) / seats;
  return [
    poly([[0, 0], [w, 0], [w, d], [w - chaiseW, d], [w - chaiseW, rowD], [0, rowD]], true, "outline"),
    ...range(seats).map(i => rect(arm + i * seatW, back, seatW, rowD - back - front, 30, "detail-fill")),
    rect(w - chaiseW, back, chaiseW - back, d - back - front, 30, "detail-fill"),
    rect(0, 0, w, back, 30, "detail-fill"),
    rect(w - back, 0, back, d, 30, "detail-fill"),
    rect(0, 0, arm, rowD, 30, "detail-fill"),
  ];
}
// 懒人沙发：不规则圆形，中间压出坐窝。
function beanbag(w: number, d: number): Shape[] {
  const cx = w / 2, cy = d / 2, rx = w / 2 / 1.08, ry = d / 2 / 1.08;
  const outline = range(24).map((i): [number, number] => {
    const a = Math.PI * 2 * i / 24, k = 1 + .06 * Math.sin(3 * a) + .02 * Math.cos(5 * a);
    return [cx + Math.cos(a) * rx * k, cy + Math.sin(a) * ry * k];
  });
  return [poly(outline, true, "outline"), ellipse(cx, cy + ry * .12, rx * .5, ry * .45, "detail")];
}
// 婴儿床：四面围栏，栏杆按 100 mm 间距。
function crib(w: number, d: number): Shape[] {
  const rail = Math.min(50, w * .05, d * .08), slats = range(Math.max(0, Math.floor((w - 2 * rail) / 100) - 1)).map(i => rail + 100 * (i + 1));
  return [rect(0, 0, w, d, 20), rect(rail, rail, w - 2 * rail, d - 2 * rail, 10, "detail-fill"),
    ...slats.flatMap(x => [line(x, 0, x, rail), line(x, d - rail, x, d)])];
}
function roundTable(w: number, d: number): Shape[] {
  const rim = Math.min(50, w * .06, d * .06);
  return [ellipse(w / 2, d / 2, w / 2, d / 2), ellipse(w / 2, d / 2, w / 2 - rim, d / 2 - rim, "detail")];
}
function barStool(w: number, d: number): Shape[] {
  const { cx, cy, r } = center(w, d);
  return [circle(cx, cy, r, "outline"), circle(cx, cy, r * .72), circle(cx, cy, r * .2, "detail-fill")];
}
function doubleVanity(w: number, d: number): Shape[] {
  const bw = Math.min(450, w * .34), top = 60, bottom = d * .66, front = d - Math.min(60, d * .12), cy = (top + bottom) / 2;
  return [rect(0, 0, w, d, 20), ...[w / 4, w * 3 / 4].flatMap(x => [rect(x - bw / 2, top, bw, bottom - top, 60, "wet"), circle(x, cy, 20)]),
    line(0, front, w, front), line(w / 2, front, w / 2, d)];
}
// 办公椅：五星脚轮在下，座面与靠背在上。
function officeChair(w: number, d: number): Shape[] {
  const { cx, cy, r } = center(w, d), wheel = Math.min(30, r * .1), reach = r - wheel;
  const legs = range(5).flatMap(i => {
    const a = Math.PI * 2 * i / 5 + Math.PI / 2, x = cx + Math.cos(a) * reach, y = cy + Math.sin(a) * reach;
    return [line(cx, cy, x, y), circle(x, y, wheel)];
  });
  const seat = r * 1.2, back = Math.min(90, d * .15);
  return [...legs, rect(cx - seat / 2, cy - seat / 2 + back * .3, seat, seat * .85, 80), rect(cx - seat * .45, cy - seat / 2 - back * .2, seat * .9, back, 40, "detail-fill")];
}

const styleBuilders: Record<string, (width: number, depth: number) => Shape[]> = {
  "sofa-corner": cornerSofa, beanbag, crib, "round-table": roundTable, "bar-stool": barStool, "vanity-double": doubleVanity, "office-chair": officeChair,
};
/** 有专用图例的款式；其余款式沿用所属品类的图例。 */
export const styleShapeKeys = Object.keys(styleBuilders);

const builders: Record<string, (width: number, depth: number) => Shape[]> = {
  bed, "kids-bed": kidsBed, sofa, "lounge-chair": loungeChair, chair, "dining-set": diningSet,
  "dining-table": (w, d) => tableTop(w, d), "coffee-table": (w, d) => tableTop(w, d, 60, 60), desk, dresser, nightstand, "side-table": sideTable,
  wardrobe, "tv-cabinet": tvCabinet, sideboard: cabinet(500), "shoe-cabinet": cabinet(400), "storage-cabinet": storageCabinet, bookshelf, "coat-rack": coatRack, refrigerator,
  "kitchen-cabinet": kitchenCabinet, stove, sink, toilet, washbasin, vanity, shower, "washing-machine": washingMachine, rug, curtain,
  "wall-art": wallArt, "wall-mirror": wallMirror, "wall-tv": wallTv, "wall-shelf": wallShelf, "wall-lamp": wallLamp,
  "floor-lamp": floorLamp, plant, "floor-air-conditioner": floorAirConditioner, "air-purifier": airPurifier, piano, "bay-cushion": bayCushion,
  "kitchen-island": kitchenIsland, dishwasher, bathtub, treadmill, "water-heater": waterHeater, "wall-air-conditioner": wallAirConditioner,
};
export const shapeCategories = Object.keys(builders);
// 未知类别只画占地外框，保证新类别上线前仍可见、可点选。
export function furnitureShapes(f: Furniture): Shape[] {
  if (isOpenShower(f)) return openShower(f.width, f.depth);
  const style = furnitureStyle(f);
  const styled = style && styleBuilders[style.key];
  if (styled) return styled(f.width, f.depth);
  return builders[f.categoryId]?.(f.width, f.depth) ?? [rect(0, 0, f.width, f.depth)];
}
