import * as THREE from "three";
import { diningSeats, furnitureStyle } from "@tonycc/plan-editor";
import { RoundedBoxGeometry } from "three/examples/jsm/geometries/RoundedBoxGeometry.js";
import { mergeGeometries } from "three/examples/jsm/utils/BufferGeometryUtils.js";
import { buildFloorplan3dModel, WALL_PARTS, type Floorplan3dModelSpec, type Floorplan3dModelType } from "./floorplan3dModels";
import type { FurnitureNode3D, OpeningVisual3D, WallFace3D } from "./planScene3d";

export type ProceduralFurnitureGroup =
  | "卧室"
  | "客厅"
  | "餐厨"
  | "卫浴"
  | "家电"
  | "书房 · 休闲";

export type ProceduralModelKey =
  // 卧室 (12)
  | "bed-180"
  | "bed-150"
  | "bed-single"
  | "crib"
  | "nightstand"
  | "wardrobe"
  | "wardrobe-small"
  | "dresser"
  | "desk"
  | "chair"
  | "bookshelf"
  | "bay-cushion"
  // 客厅 (14)
  | "sofa-3"
  | "sofa-2"
  | "sofa-corner"
  | "sofa-1"
  | "beanbag"
  | "coffee-table"
  | "side-table"
  | "tv-cabinet"
  | "rug"
  | "shoe-cabinet"
  | "entry-cabinet"
  | "floor-lamp"
  | "plant"
  | "plant-large"
  // 餐厨 (11)
  | "dining-table"
  | "dining-table-6"
  | "round-table"
  | "dining-chair"
  | "kitchen-island"
  | "bar-stool"
  | "kitchen-counter"
  | "gas-stove"
  | "sink"
  | "fridge"
  | "sideboard"
  // 卫浴 (8)
  | "toilet"
  | "vanity"
  | "vanity-double"
  | "shower"
  | "bathtub"
  | "washer"
  | "water-heater"
  | "storage-cabinet"
  // 家电 (9)
  | "tv-65"
  | "tv-55"
  | "fridge-french"
  | "floor-ac"
  | "wall-ac"
  | "dishwasher"
  | "oven-tower"
  | "dryer"
  | "air-purifier"
  // 书房 · 休闲 (6)
  | "long-desk"
  | "office-chair"
  | "bookshelf-large"
  | "piano"
  | "treadmill"
  | "reading-chair"
  // 兼容项目既有扩展品类
  | "dining-set"
  | "curtain"
  | "coat-rack"
  | "soft-decor"
  | "wall-art"
  | "wall-mirror"
  | "wall-shelf"
  | "wall-lamp";

export interface ProceduralFurnitureCatalogItem {
  key: ProceduralModelKey;
  name: string;
  group: ProceduralFurnitureGroup;
  semanticCategory: string;
  widthMm: number;
  depthMm: number;
  /** 参考模型的原始高度，实际家具按比例调整。 */
  heightMm: number;
  model: Floorplan3dModelType;
  color: string;
}

/**
 * 完整收录 floorplan-3d 的 60 款程序化 3D 家具清单（6 大类：卧室 12、客厅 14、餐厨 11、卫浴 8、家电 9、书房·休闲 6）。
 */
export const PROCEDURAL_FURNITURE_3D_CATALOG: readonly ProceduralFurnitureCatalogItem[] = [
  // 卧室 (12)
  { key: "bed-180", name: "双人床 1.8m", group: "卧室", semanticCategory: "bed", widthMm: 1800, depthMm: 2000, heightMm: 1080, model: "bed", color: "#c9d6df" },
  { key: "bed-150", name: "双人床 1.5m", group: "卧室", semanticCategory: "bed", widthMm: 1500, depthMm: 2000, heightMm: 1080, model: "bed", color: "#d8c7dc" },
  { key: "bed-single", name: "单人床", group: "卧室", semanticCategory: "bed", widthMm: 1200, depthMm: 2000, heightMm: 1080, model: "bed", color: "#e8d5b5" },
  { key: "crib", name: "婴儿床", group: "卧室", semanticCategory: "kids-bed", widthMm: 1250, depthMm: 700, heightMm: 1000, model: "crib", color: "#efe3d0" },
  { key: "nightstand", name: "床头柜", group: "卧室", semanticCategory: "nightstand", widthMm: 450, depthMm: 400, heightMm: 500, model: "nightstand", color: "#e8dccb" },
  { key: "wardrobe", name: "衣柜", group: "卧室", semanticCategory: "wardrobe", widthMm: 2000, depthMm: 600, heightMm: 2200, model: "wardrobe", color: "#efe6d8" },
  { key: "wardrobe-small", name: "小衣柜", group: "卧室", semanticCategory: "wardrobe", widthMm: 1200, depthMm: 550, heightMm: 2200, model: "wardrobe", color: "#efe6d8" },
  { key: "dresser", name: "梳妆台", group: "卧室", semanticCategory: "dresser", widthMm: 1000, depthMm: 450, heightMm: 750, model: "dresser", color: "#efe6d8" },
  { key: "desk", name: "书桌", group: "卧室", semanticCategory: "desk", widthMm: 1200, depthMm: 600, heightMm: 745, model: "desk", color: "#e2cfb4" },
  { key: "chair", name: "椅子", group: "卧室", semanticCategory: "chair", widthMm: 450, depthMm: 480, heightMm: 860, model: "chair", color: "#cfc6b8" },
  { key: "bookshelf", name: "书架", group: "卧室", semanticCategory: "bookshelf", widthMm: 800, depthMm: 300, heightMm: 1800, model: "bookshelf", color: "#e2cfb4" },
  { key: "bay-cushion", name: "飘窗垫", group: "卧室", semanticCategory: "bay-cushion", widthMm: 1800, depthMm: 520, heightMm: 530, model: "baycushion", color: "#e7dccd" },

  // 客厅 (14)
  { key: "sofa-3", name: "三人沙发", group: "客厅", semanticCategory: "sofa", widthMm: 2400, depthMm: 900, heightMm: 850, model: "sofa", color: "#b7c4b0" },
  { key: "sofa-2", name: "双人沙发", group: "客厅", semanticCategory: "sofa", widthMm: 1700, depthMm: 880, heightMm: 850, model: "sofa", color: "#c3cbd6" },
  { key: "sofa-corner", name: "转角沙发", group: "客厅", semanticCategory: "sofa", widthMm: 2800, depthMm: 1700, heightMm: 820, model: "cornersofa", color: "#b7c4b0" },
  { key: "sofa-1", name: "单人沙发", group: "客厅", semanticCategory: "lounge-chair", widthMm: 850, depthMm: 850, heightMm: 850, model: "armchair", color: "#d6b99a" },
  { key: "beanbag", name: "懒人沙发", group: "客厅", semanticCategory: "lounge-chair", widthMm: 800, depthMm: 800, heightMm: 720, model: "beanbag", color: "#e0b98f" },
  { key: "coffee-table", name: "茶几", group: "客厅", semanticCategory: "coffee-table", widthMm: 1300, depthMm: 650, heightMm: 400, model: "coffeetable", color: "#e8dccb" },
  { key: "side-table", name: "边几", group: "客厅", semanticCategory: "side-table", widthMm: 500, depthMm: 500, heightMm: 545, model: "sidetable", color: "#d9c3a3" },
  { key: "tv-cabinet", name: "电视柜", group: "客厅", semanticCategory: "tv-cabinet", widthMm: 2400, depthMm: 400, heightMm: 500, model: "tvstand", color: "#e2cfb4" },
  { key: "rug", name: "地毯", group: "客厅", semanticCategory: "rug", widthMm: 2400, depthMm: 1700, heightMm: 14, model: "rug", color: "#d9cbb8" },
  { key: "shoe-cabinet", name: "鞋柜", group: "客厅", semanticCategory: "shoe-cabinet", widthMm: 1000, depthMm: 350, heightMm: 1025, model: "shoecab", color: "#efe6d8" },
  { key: "entry-cabinet", name: "玄关柜", group: "客厅", semanticCategory: "shoe-cabinet", widthMm: 1400, depthMm: 380, heightMm: 1025, model: "shoecab", color: "#e6dccc" },
  { key: "floor-lamp", name: "落地灯", group: "客厅", semanticCategory: "floor-lamp", widthMm: 450, depthMm: 450, heightMm: 1580, model: "floorlamp", color: "#3d3a34" },
  { key: "plant", name: "绿植", group: "客厅", semanticCategory: "plant", widthMm: 500, depthMm: 500, heightMm: 1420, model: "plant", color: "#a9c39b" },
  { key: "plant-large", name: "大绿植", group: "客厅", semanticCategory: "plant", widthMm: 700, depthMm: 700, heightMm: 1580, model: "plant", color: "#9dbb8c" },

  // 餐厨 (11)
  { key: "dining-table", name: "餐桌", group: "餐厨", semanticCategory: "dining-table", widthMm: 1400, depthMm: 800, heightMm: 750, model: "table", color: "#e2cfb4" },
  { key: "dining-table-6", name: "六人餐桌", group: "餐厨", semanticCategory: "dining-table", widthMm: 1800, depthMm: 900, heightMm: 750, model: "table", color: "#d8c2a2" },
  { key: "round-table", name: "圆桌", group: "餐厨", semanticCategory: "dining-table", widthMm: 1000, depthMm: 1000, heightMm: 750, model: "roundtable", color: "#e2cfb4" },
  { key: "dining-chair", name: "餐椅", group: "餐厨", semanticCategory: "chair", widthMm: 450, depthMm: 480, heightMm: 860, model: "chair", color: "#cfc6b8" },
  { key: "kitchen-island", name: "岛台", group: "餐厨", semanticCategory: "kitchen-island", widthMm: 1800, depthMm: 900, heightMm: 890, model: "island", color: "#e9e5de" },
  { key: "bar-stool", name: "吧椅", group: "餐厨", semanticCategory: "chair", widthMm: 420, depthMm: 420, heightMm: 775, model: "barstool", color: "#6b5d4c" },
  { key: "kitchen-counter", name: "橱柜台面", group: "餐厨", semanticCategory: "kitchen-cabinet", widthMm: 1600, depthMm: 600, heightMm: 860, model: "counter", color: "#e9e5de" },
  { key: "gas-stove", name: "燃气灶", group: "餐厨", semanticCategory: "stove", widthMm: 750, depthMm: 450, heightMm: 860, model: "stove", color: "#dcdcdc" },
  { key: "sink", name: "水槽", group: "餐厨", semanticCategory: "sink", widthMm: 800, depthMm: 450, heightMm: 860, model: "ksink", color: "#e1e6ea" },
  { key: "fridge", name: "冰箱", group: "餐厨", semanticCategory: "refrigerator", widthMm: 700, depthMm: 700, heightMm: 1800, model: "fridge", color: "#dfe4e8" },
  { key: "sideboard", name: "餐边柜", group: "餐厨", semanticCategory: "sideboard", widthMm: 1600, depthMm: 400, heightMm: 850, model: "cabinet", color: "#efe6d8" },

  // 卫浴 (8)
  { key: "toilet", name: "马桶", group: "卫浴", semanticCategory: "toilet", widthMm: 400, depthMm: 700, heightMm: 790, model: "toilet", color: "#ffffff" },
  { key: "vanity", name: "浴室柜", group: "卫浴", semanticCategory: "vanity", widthMm: 800, depthMm: 500, heightMm: 810, model: "vanity", color: "#eef1f3" },
  { key: "vanity-double", name: "双盆浴室柜", group: "卫浴", semanticCategory: "vanity", widthMm: 1200, depthMm: 500, heightMm: 810, model: "vanity", color: "#eef1f3" },
  { key: "shower", name: "淋浴房", group: "卫浴", semanticCategory: "shower", widthMm: 900, depthMm: 900, heightMm: 2000, model: "shower", color: "#e4edf2" },
  { key: "bathtub", name: "浴缸", group: "卫浴", semanticCategory: "bathtub", widthMm: 1600, depthMm: 750, heightMm: 560, model: "bathtub", color: "#eef3f6" },
  { key: "washer", name: "洗衣机", group: "卫浴", semanticCategory: "washing-machine", widthMm: 600, depthMm: 600, heightMm: 850, model: "washer", color: "#e6ebee" },
  { key: "water-heater", name: "电热水器", group: "卫浴", semanticCategory: "water-heater", widthMm: 800, depthMm: 450, heightMm: 880, model: "waterheater", color: "#f4f4f2" },
  { key: "storage-cabinet", name: "储物柜", group: "卫浴", semanticCategory: "storage-cabinet", widthMm: 1000, depthMm: 400, heightMm: 850, model: "cabinet", color: "#efe6d8" },

  // 家电 (9)
  { key: "tv-65", name: "65 寸电视", group: "家电", semanticCategory: "wall-tv", widthMm: 1450, depthMm: 80, heightMm: 816, model: "tv", color: "#1d1d1f" },
  { key: "tv-55", name: "55 寸电视", group: "家电", semanticCategory: "wall-tv", widthMm: 1230, depthMm: 80, heightMm: 692, model: "tv", color: "#1d1d1f" },
  { key: "fridge-french", name: "对开门冰箱", group: "家电", semanticCategory: "refrigerator", widthMm: 910, depthMm: 700, heightMm: 1800, model: "fridge", color: "#c9ced3" },
  { key: "floor-ac", name: "柜机空调", group: "家电", semanticCategory: "floor-air-conditioner", widthMm: 500, depthMm: 380, heightMm: 1800, model: "aircon", color: "#f6f7f8" },
  { key: "wall-ac", name: "挂机空调", group: "家电", semanticCategory: "wall-air-conditioner", widthMm: 900, depthMm: 250, heightMm: 330, model: "acwall", color: "#f6f7f8" },
  { key: "dishwasher", name: "洗碗机", group: "家电", semanticCategory: "dishwasher", widthMm: 600, depthMm: 600, heightMm: 840, model: "dishwasher", color: "#c9ced3" },
  { key: "oven-tower", name: "蒸烤箱高柜", group: "家电", semanticCategory: "storage-cabinet", widthMm: 600, depthMm: 600, heightMm: 2100, model: "ovencol", color: "#efe6d8" },
  { key: "dryer", name: "烘干机", group: "家电", semanticCategory: "washing-machine", widthMm: 600, depthMm: 600, heightMm: 850, model: "dryer", color: "#e6ebee" },
  { key: "air-purifier", name: "空气净化器", group: "家电", semanticCategory: "air-purifier", widthMm: 400, depthMm: 300, heightMm: 720, model: "purifier", color: "#f4f4f2" },

  // 书房 · 休闲 (6)
  { key: "long-desk", name: "长书桌", group: "书房 · 休闲", semanticCategory: "desk", widthMm: 1600, depthMm: 700, heightMm: 745, model: "desk", color: "#d8c2a2" },
  { key: "office-chair", name: "办公椅", group: "书房 · 休闲", semanticCategory: "chair", widthMm: 620, depthMm: 620, heightMm: 1320, model: "officechair", color: "#4a4f55" },
  { key: "bookshelf-large", name: "大书架", group: "书房 · 休闲", semanticCategory: "bookshelf", widthMm: 1600, depthMm: 350, heightMm: 1800, model: "bookshelf", color: "#e2cfb4" },
  { key: "piano", name: "立式钢琴", group: "书房 · 休闲", semanticCategory: "piano", widthMm: 1500, depthMm: 600, heightMm: 1280, model: "piano", color: "#1f1d1b" },
  { key: "treadmill", name: "跑步机", group: "书房 · 休闲", semanticCategory: "treadmill", widthMm: 800, depthMm: 1800, heightMm: 1290, model: "treadmill", color: "#3a3a3c" },
  { key: "reading-chair", name: "阅读椅", group: "书房 · 休闲", semanticCategory: "lounge-chair", widthMm: 750, depthMm: 800, heightMm: 850, model: "armchair", color: "#c9a98a" },
];

const CATALOG_BY_KEY = new Map<ProceduralModelKey, ProceduralFurnitureCatalogItem>(
  PROCEDURAL_FURNITURE_3D_CATALOG.map((entry) => [entry.key, entry]),
);

/** 目录款式（presetId `style:<key>`）对应的程序化模型。 */
export const STYLE_MODEL_KEYS: Readonly<Record<string, ProceduralModelKey>> = {
  "sofa-corner": "sofa-corner",
  "sofa-single": "sofa-1",
  beanbag: "beanbag",
  "plant-large": "plant-large",
  crib: "crib",
  "dining-table-6": "dining-table-6",
  "round-table": "round-table",
  "bar-stool": "bar-stool",
  "oven-tower": "oven-tower",
  "vanity-double": "vanity-double",
  "long-desk": "long-desk",
  "office-chair": "office-chair",
  "bookshelf-large": "bookshelf-large",
  "entry-cabinet": "entry-cabinet",
  dryer: "dryer",
  "tv-55": "tv-55",
};

/**
 * 按品类隔离的名称细分规则：仅在允许的 categoryId 内按名称关键词选择子模型，绝不跨品类或跨挂墙/落地类型覆盖。
 */
const CATEGORY_LABEL_RULES: Readonly<Partial<Record<string, readonly [RegExp, ProceduralModelKey][]>>> = {
  bed: [
    [/双人床.*1\.8|1\.8.*床/, "bed-180"],
    [/双人床.*1\.5|1\.5.*床/, "bed-150"],
    [/单人床/, "bed-single"],
  ],
  "kids-bed": [
    [/婴儿床/, "crib"],
    [/单人床/, "bed-single"],
  ],
  wardrobe: [[/小衣柜/, "wardrobe-small"]],
  desk: [[/长书桌|双人书桌/, "long-desk"]],
  chair: [
    [/办公椅|电脑椅|人体工学椅/, "office-chair"],
    [/吧椅|吧台椅|高脚凳/, "bar-stool"],
    [/餐椅/, "dining-chair"],
  ],
  bookshelf: [[/大书架|满墙书柜/, "bookshelf-large"]],
  sofa: [
    [/转角沙发|l型沙发|贵妃沙发/i, "sofa-corner"],
    [/三人沙发/, "sofa-3"],
    [/双人沙发/, "sofa-2"],
    [/单人沙发/, "sofa-1"],
  ],
  "lounge-chair": [
    [/懒人沙发|豆袋/, "beanbag"],
    [/单人沙发/, "sofa-1"],
    [/阅读椅|休闲椅/, "reading-chair"],
  ],
  "shoe-cabinet": [
    [/玄关柜/, "entry-cabinet"],
    [/鞋柜/, "shoe-cabinet"],
  ],
  "dining-table": [
    [/六人餐桌|长餐桌/, "dining-table-6"],
    [/圆桌|圆餐桌|圆形餐桌/, "round-table"],
  ],
  "kitchen-cabinet": [
    [/岛台|中岛/, "kitchen-island"],
    [/洗碗机/, "dishwasher"],
    [/蒸烤箱|烤箱高柜|电器柜/, "oven-tower"],
  ],
  refrigerator: [[/对开门冰箱|双开门冰箱|十字门冰箱/, "fridge-french"]],
  washbasin: [[/双盆浴室柜|双台盆/, "vanity-double"]],
  vanity: [[/双盆浴室柜|双台盆/, "vanity-double"]],
  shower: [[/浴缸/, "bathtub"]],
  "washing-machine": [[/烘干机|干衣机/, "dryer"]],
  "storage-cabinet": [
    [/电热水器|热水器/, "water-heater"],
    [/蒸烤箱|烤箱高柜|电器柜/, "oven-tower"],
  ],
  "wall-tv": [
    [/65.*电视/, "tv-65"],
    [/55.*电视/, "tv-55"],
  ],
  "wall-shelf": [[/挂机空调|壁挂空调/, "wall-ac"]],
  "soft-decor": [
    [/飘窗垫|飘窗/, "bay-cushion"],
    [/落地灯/, "floor-lamp"],
    [/大绿植|大型绿植|琴叶榕|龟背竹/, "plant-large"],
    [/绿植|盆栽|植物/, "plant"],
    [/柜机空调|立式空调/, "floor-ac"],
    [/空气净化器|净化器/, "air-purifier"],
    [/立式钢琴|钢琴|电钢/, "piano"],
    [/跑步机|健身/, "treadmill"],
  ],
};

export interface ProceduralFurnitureOptions {
  /** 金属与光滑表面的环境反射。 */
  envMap?: THREE.Texture | null;
  /** 见 {@link needsWallClear}。 */
  keepWallClear?: boolean;
}

/** 家具背面离墙不超过这个距离时视为靠墙 (m)。 */
const WALL_GAP_M = 0.2;
/** 挂墙部件的中心高度 (m)，矮墙挂不住。 */
const WALL_PART_Y_M = 1.5;

/** 自带挂墙部件的家具；列出的独立挂墙家具已存在时，不再重复画。 */
const WALL_PART_CATEGORIES: Readonly<Partial<Record<string, readonly string[]>>> = {
  "tv-cabinet": ["wall-tv", "wall-art"],
  washbasin: ["wall-mirror"],
  vanity: ["wall-mirror"],
  "kitchen-cabinet": ["wall-shelf"],
  stove: ["wall-shelf"],
  sink: ["wall-shelf"],
};

/** 自带挂墙部件的离地范围 (m)，部件按固定标高绘制，不随家具高度变化。 */
const WALL_PART_RANGE_M: Readonly<Partial<Record<string, readonly [number, number]>>> = {
  "tv-cabinet": [0.88, 1.72],
  washbasin: [1.18, 2],
  vanity: [1.18, 2],
  "kitchen-cabinet": [1.46, 2.17],
  stove: [1.54, 2.32],
  sink: [1.46, 2.17],
};
/** 不替代自带部件，只在高度重叠时让其让位的挂墙电器。 */
const WALL_APPLIANCES: readonly string[] = ["water-heater", "wall-air-conditioner"];

/** 背后没有墙、有门窗，或本侧墙面已有对应的挂墙家具时，不画自带的吊柜、烟机、镜子和电视。 */
export function needsWallClear(
  item: FurnitureNode3D,
  scene: {
    wallFaces: readonly Pick<WallFace3D, "corners" | "normal">[];
    openings: readonly Pick<OpeningVisual3D, "center" | "width">[];
    furniture: readonly FurnitureNode3D[];
  },
): boolean {
  const wallCategories = WALL_PART_CATEGORIES[item.categoryId];
  if (!wallCategories) return false;
  const range = WALL_PART_RANGE_M[item.categoryId];
  const conflicts = (other: FurnitureNode3D) =>
    wallCategories.includes(other.categoryId)
    || (WALL_APPLIANCES.includes(other.categoryId) && !!range
      && other.position.y < range[1] && other.position.y + other.height > range[0]);
  const cos = Math.cos(item.rotationY);
  const sin = Math.sin(item.rotationY);
  // 家具局部坐标：x 沿面宽，z 为超出背面的距离
  const local = (point: { x: number; z: number }) => {
    const dx = point.x - item.position.x;
    const dz = point.z - item.position.z;
    return { x: dx * cos - dz * sin, z: dx * sin + dz * cos - item.depth / 2 };
  };
  const behind = (point: { x: number; z: number }, width: number) => {
    const { x, z } = local(point);
    return Math.abs(x) < (item.width + width) / 2 - 0.02 && Math.abs(z) < 0.4;
  };

  const faces = scene.wallFaces.filter(({ corners, normal }) =>
    normal.x * sin + normal.z * cos < -0.95
    && Math.abs(local(corners[0]).z) < WALL_GAP_M
    && Math.min(...corners.map(({ y }) => y)) <= WALL_PART_Y_M
    && Math.max(...corners.map(({ y }) => y)) >= WALL_PART_Y_M);
  const backed = [-0.4, 0, 0.4].every((ratio) => faces.some(({ corners }) => {
    const xs = corners.map((corner) => local(corner).x);
    return Math.min(...xs) <= ratio * item.width && Math.max(...xs) >= ratio * item.width;
  }));
  if (!backed) return true;

  return scene.openings.some((opening) => behind(opening.center, opening.width))
    || scene.furniture.some((other) =>
      conflicts(other)
      // 朝向相反的挂在墙的另一侧
      && Math.cos(other.rotationY - item.rotationY) > 0.5
      && behind(other.position, other.width));
}

/**
 * 将 FurnitureNode3D 解析为对应的程序化 3D 模型键：
 * 1) 目录款式（style:*）按款式取模型；
 * 2) 按 categoryId 锁定所属品类，仅在该品类允许的规则内按名称关键词细分（旧方案与自定义家具没有款式信息）；
 * 3) 最后按品类与真实尺寸取默认款，尺寸只选同一造型的大小档，不改变种类。
 */
export function resolveProceduralModelKey(item: FurnitureNode3D): ProceduralModelKey {
  const style = furnitureStyle({ categoryId: item.categoryId, presetId: item.presetId?.trim() ?? "" });
  if (style && STYLE_MODEL_KEYS[style.key]) return STYLE_MODEL_KEYS[style.key];

  const cat = item.categoryId.toLowerCase();
  const label = item.label?.trim() ?? "";
  const scopedRules = CATEGORY_LABEL_RULES[cat];
  if (label && scopedRules) {
    // 挂墙件不走落地软装关键词细分
    if (!(cat === "soft-decor" && item.isWallMounted)) {
      for (const [pattern, key] of scopedRules) {
        if (pattern.test(label)) return key;
      }
    }
  }

  const w = item.width;
  const d = item.depth;

  switch (cat) {
    case "bed":
      if (w >= 1.7) return "bed-180";
      if (w >= 1.4) return "bed-150";
      return "bed-single";
    case "kids-bed":
      // 婴儿床尺寸上限约 1.45m × 0.90m；常规儿童床（如 1.2m × 2.0m）渲染为单人床而非四面围栏婴儿床
      return Math.max(w, d) <= 1.45 && Math.min(w, d) <= 0.9 ? "crib" : "bed-single";
    case "nightstand":
      return "nightstand";
    case "wardrobe":
      return w >= 1.55 ? "wardrobe" : "wardrobe-small";
    case "dresser":
      return "dresser";
    case "desk":
      return w >= 1.5 ? "long-desk" : "desk";
    case "chair":
      return "dining-chair";
    case "bookshelf":
      return w >= 1.25 ? "bookshelf-large" : "bookshelf";
    case "sofa":
      if (w >= 2.05) return "sofa-3";
      if (w >= 1.3) return "sofa-2";
      return "sofa-1";
    case "lounge-chair":
      return "reading-chair";
    case "coffee-table":
      return "coffee-table";
    case "side-table":
      return "side-table";
    case "tv-cabinet":
      return "tv-cabinet";
    case "rug":
      return "rug";
    case "curtain":
      return "curtain";
    case "shoe-cabinet":
      return w >= 1.25 ? "entry-cabinet" : "shoe-cabinet";
    case "dining-set":
      return "dining-set";
    case "dining-table":
      return w >= 1.65 ? "dining-table-6" : "dining-table";
    case "kitchen-cabinet":
      return "kitchen-counter";
    case "stove":
      return "gas-stove";
    case "sink":
      return "sink";
    case "refrigerator":
      return w >= 0.82 ? "fridge-french" : "fridge";
    case "sideboard":
      return "sideboard";
    case "toilet":
      return "toilet";
    case "washbasin":
    case "vanity":
      return w >= 1.1 ? "vanity-double" : "vanity";
    case "shower":
      return "shower";
    case "washing-machine":
      return "washer";
    case "storage-cabinet":
      return "storage-cabinet";
    case "coat-rack":
      return "coat-rack";
    case "wall-art":
      return "wall-art";
    case "wall-mirror":
      return "wall-mirror";
    case "wall-tv":
      return w >= 1.35 ? "tv-65" : "tv-55";
    case "wall-shelf":
      return "wall-shelf";
    case "wall-lamp":
      return "wall-lamp";
    case "floor-lamp":
      return "floor-lamp";
    case "plant":
      return "plant";
    case "floor-air-conditioner":
      return "floor-ac";
    case "air-purifier":
      return "air-purifier";
    case "piano":
      return "piano";
    case "bay-cushion":
      return "bay-cushion";
    case "kitchen-island":
      return "kitchen-island";
    case "dishwasher":
      return "dishwasher";
    case "bathtub":
      return "bathtub";
    case "treadmill":
      return "treadmill";
    case "water-heater":
      return "water-heater";
    case "wall-air-conditioner":
      return "wall-ac";
    case "soft-decor":
      if (item.isWallMounted) return "wall-shelf";
      // 名称没有说明具体物品时用中性造型，不按尺寸猜测
      return "soft-decor";
    default:
      // 未知品类也不使用光秃方块，区分挂墙与落地
      return item.isWallMounted ? "wall-shelf" : "sideboard";
  }
}

// ============================================================================
// 参考模型的尺寸适配
// ============================================================================

const MODEL_BACK_TO_PLUS_Z = Math.PI;

function seedOf(item: FurnitureNode3D): number {
  let seed = Math.round(item.width * 7000 + item.depth * 13000);
  for (const char of item.id) seed = (Math.imul(seed, 31) + char.charCodeAt(0)) | 0;
  return seed;
}

/**
 * 参考模型背面朝 -z，项目家具背面朝 +z；以底面为基准按比例调整高度。
 * 挂墙部件保持原大小，只随台面高度 baseHeight 的变化平移。
 */
function addModel(
  parent: THREE.Group,
  type: Floorplan3dModelType,
  spec: Floorplan3dModelSpec,
  scaleY = 1,
  { z = 0, baseHeight = 0 }: { z?: number; baseHeight?: number } = {},
): THREE.Group {
  const model = buildFloorplan3dModel(type, spec);
  model.rotation.y = MODEL_BACK_TO_PLUS_Z;
  model.scale.set(1, scaleY, 1);
  model.position.z = z;
  const wallParts = model.getObjectByName(WALL_PARTS);
  if (wallParts) {
    wallParts.scale.y = 1 / scaleY;
    wallParts.position.y = (baseHeight * (scaleY - 1)) / scaleY;
  }
  parent.add(model);
  return model;
}

/** 按包围盒把模型落到 0 高度，并调整到指定总高。 */
function fitModelHeight(model: THREE.Group, height: number) {
  model.updateMatrixWorld(true);
  const box = new THREE.Box3().setFromObject(model);
  const scale = height / Math.max(0.01, box.max.y - box.min.y);
  model.scale.set(1, scale, 1);
  model.position.y = -box.min.y * scale;
}

function buildDresser(group: THREE.Group, h: number, spec: Floorplan3dModelSpec) {
  // h 不超过 0.8m 时是台面高度，镜子按参考模型加在上方；达到 tall 后镜子计入总高。
  // 中间平滑过渡：tall 略高于 0.8m 台面加镜子的总高，保证总高不随 h 增加而下降。
  const mirrorTop = 0.038;
  const fullRadius = Math.min(0.34, spec.width * 0.3);
  const lowTotal = 0.8 + mirrorTop + fullRadius * 2;
  const tall = lowTotal + 0.02;
  const t = Math.min(1, Math.max(0, (h - 0.8) / (tall - 0.8)));
  const total = h >= tall ? h : lowTotal + 0.02 * t;
  const tableH = h <= 0.8 ? h : 0.8 + (Math.max(tall, h) * 0.68 - 0.8) * t;
  const mirrorRadius = h <= 0.8 ? fullRadius : Math.min(fullRadius, (total - tableH - mirrorTop) / 2);
  addModel(group, "dresser", { ...spec, height: tableH, mirrorRadius });
}

function buildDiningSet(group: THREE.Group, w: number, h: number, d: number, spec: Floorplan3dModelSpec) {
  const { tableW, tableD, chairs } = layoutDiningSet(w, d);
  const table = addModel(group, "table", { ...spec, width: tableW, depth: tableD, color: catalogColor("dining-table") });
  table.userData.diningTable = true;
  for (const chair of chairs) {
    const holder = new THREE.Group();
    addModel(holder, "chair", { ...spec, width: chair.width, depth: chair.depth, color: catalogColor("dining-chair") }, h / 0.86);
    holder.position.set(chair.x, 0, chair.z);
    holder.rotation.y = chair.rotationY;
    group.add(holder);
  }
}

const COUNTER_HEIGHT = 0.86;
/** 超过参考高度这个倍数时，不再按比例拉高。 */
const MAX_STRETCH = 1.4;

/** 带挂墙部件的台面类家具：高度明显超过台面时视为含挂墙部件的总高，台面保持参考高度。 */
function baseScale(height: number, referenceHeight: number): number {
  const scale = height / referenceHeight;
  return scale > MAX_STRETCH ? 1 : scale;
}

/** 灶具与水槽在参考项目中嵌在橱柜台面上；这里是独立家具，因此连同下方橱柜一起画。 */
function buildCounterUnit(group: THREE.Group, type: "stove" | "ksink", h: number, spec: Floorplan3dModelSpec) {
  const scaleY = baseScale(h, COUNTER_HEIGHT);
  addModel(
    group,
    "counter",
    { ...spec, color: catalogColor("kitchen-counter"), bare: true, hood: type === "stove" },
    scaleY,
    { baseHeight: COUNTER_HEIGHT },
  );
  const depth = Math.min(0.45, spec.depth - 0.06);
  const back = 0.06;
  const wallGap = spec.depth / 2 - depth / 2 - back < 0 ? 0 : back;
  addModel(
    group,
    type,
    { ...spec, width: Math.min(spec.width - 0.04, type === "stove" ? 0.75 : 0.8), depth, wallGap },
    scaleY,
    { z: spec.depth / 2 - depth / 2 - wallGap, baseHeight: COUNTER_HEIGHT },
  );
}

/** 参考热水器从地面到机身顶部的高度 (m)，落地的旧家具按它缩放。 */
const WATER_HEATER_FLOOR_HEIGHT = 2.18;

function buildReferenceModel(
  group: THREE.Group,
  item: FurnitureNode3D,
  entry: ProceduralFurnitureCatalogItem,
  options?: ProceduralFurnitureOptions,
) {
  const w = Math.max(0.2, item.width);
  const d = Math.max(0.05, item.depth);
  const h = Math.max(0.02, item.height);
  const spec: Floorplan3dModelSpec = {
    width: w,
    depth: d,
    color: entry.color,
    seed: seedOf(item),
    envMap: options?.envMap,
    keepWallClear: options?.keepWallClear,
    double: entry.key === "vanity-double" || entry.key === "fridge-french",
  };
  const referenceHeight = entry.heightMm / 1000;
  const scaleY = h / referenceHeight;

  switch (entry.model) {
    case "bed":
      if (h >= 0.6) addModel(group, "bed", spec, scaleY);
      else fitModelHeight(addModel(group, "bed", { ...spec, low: true }), h);
      break;
    case "dresser":
      buildDresser(group, h, spec);
      break;
    case "wardrobe":
    case "bookshelf":
      addModel(group, entry.model, { ...spec, height: h });
      break;
    case "cabinet":
    case "shoecab":
    case "counter":
      // 参考项目的矮柜只有约 1m 高，高柜改用同系列的通高柜门，避免拉长变形
      if (scaleY > MAX_STRETCH) addModel(group, "wardrobe", { ...spec, height: h });
      else addModel(group, entry.model, spec, scaleY, { baseHeight: referenceHeight });
      break;
    case "vanity":
      addModel(group, "vanity", spec, baseScale(h, referenceHeight), { baseHeight: referenceHeight });
      break;
    case "tvstand":
      // 柜体高到挡住电视时不再画电视
      addModel(group, "tvstand", { ...spec, keepWallClear: spec.keepWallClear || h > 1.2 }, scaleY, { baseHeight: referenceHeight });
      break;
    case "stove":
    case "ksink":
      buildCounterUnit(group, entry.model, h, spec);
      break;
    case "toilet": {
      // 品类尺寸含使用空间，洁具本身按参考尺寸靠墙摆放
      const depth = Math.min(d, 0.7);
      addModel(group, "toilet", { ...spec, width: Math.min(w, 0.4), depth }, scaleY, { z: (d - depth) / 2 });
      break;
    }
    case "roundtable":
      addModel(group, "roundtable", spec, scaleY).scale.z = d / w;
      break;
    case "plant":
      fitModelHeight(addModel(group, "plant", { ...spec, height: Math.max(0.4, h) }), h);
      break;
    case "crib":
    case "beanbag":
    case "treadmill":
    case "acwall":
    case "tv":
      fitModelHeight(addModel(group, entry.model, spec), h);
      break;
    case "officechair":
      if (h >= 1.2) addModel(group, "officechair", spec, scaleY);
      else fitModelHeight(addModel(group, "officechair", { ...spec, low: true }), h);
      break;
    case "waterheater":
      // 参考模型按挂墙标高绘制；挂墙或高度只是机身尺寸时落到家具自身范围内，与选中框一致
      if (item.isWallMounted) fitModelHeight(addModel(group, "waterheater", { ...spec, low: true }), h);
      else if (h >= 1.2) addModel(group, "waterheater", spec, h / WATER_HEATER_FLOOR_HEIGHT);
      else fitModelHeight(addModel(group, "waterheater", { ...spec, low: h < 0.6 }), h);
      break;
    case "baycushion":
      // 参考模型的长边沿深度方向；飘窗垫横放时转 90°，靠枕落在左右两端
      if (w > d) addModel(group, "baycushion", { ...spec, width: d, depth: w }, scaleY).rotation.y += Math.PI / 2;
      else addModel(group, "baycushion", spec, scaleY);
      break;
    case "rug":
      addModel(group, "rug", spec);
      break;
    default:
      addModel(group, entry.model, spec, scaleY);
  }
}

function catalogColor(key: ProceduralModelKey): string {
  return CATALOG_BY_KEY.get(key)?.color ?? "#e2cfb4";
}

interface DiningSetLayout {
  tableW: number;
  tableD: number;
  chairs: { x: number; z: number; rotationY: number; width: number; depth: number }[];
}

/** 座位数与桌椅位置同 2D 图例（plan-editor 的 diningSet）：餐椅分列桌子前后两侧，略插入桌下。 */
function layoutDiningSet(w: number, d: number): DiningSetLayout {
  const perSide = diningSeats({ width: Math.round(w * 1000) }) / 2;
  const tableW = w - 2 * Math.min(0.08, w * 0.05);
  const tableD = Math.min(0.9, d * 0.5);
  const depth = Math.min(0.5, (d - tableD) / 2 + 0.1, d / 2);
  const width = Math.min(0.45, tableW / perSide - 0.1);
  const chairs: DiningSetLayout["chairs"] = [];
  for (let i = 0; i < perSide; i += 1) {
    const x = (tableW * (i + 0.5)) / perSide - tableW / 2;
    for (const side of [-1, 1]) {
      chairs.push({ x, z: (side * (d - depth)) / 2, rotationY: side === 1 ? 0 : Math.PI, width, depth });
    }
  }
  return { tableW, tableD, chairs };
}

// ============================================================================
// 参考项目没有的品类：窗帘、衣帽架、未命名软装与挂墙装饰
// ============================================================================

function mat(
  color: number,
  roughness = 0.72,
  metalness = 0.03,
  extra: Record<string, unknown> = {},
): THREE.MeshStandardMaterial {
  return new THREE.MeshStandardMaterial({ color, roughness, metalness, ...extra });
}

function rbox(
  parent: THREE.Object3D,
  w: number,
  h: number,
  d: number,
  x: number,
  y: number,
  z: number,
  material: THREE.Material,
  radius = 0.014,
  segments = 3,
): THREE.Mesh {
  const safeW = Math.max(0.006, w);
  const safeH = Math.max(0.006, h);
  const safeD = Math.max(0.006, d);
  const maxR = Math.min(safeW, safeH, safeD) * 0.45;
  const r = Math.max(0.002, Math.min(radius, maxR));
  const mesh = new THREE.Mesh(
    new RoundedBoxGeometry(safeW, safeH, safeD, segments, r),
    material,
  );
  mesh.position.set(x, y, z);
  parent.add(mesh);
  return mesh;
}

function cyl(
  parent: THREE.Object3D,
  rTop: number,
  rBot: number,
  h: number,
  x: number,
  y: number,
  z: number,
  material: THREE.Material,
  radialSegments = 16,
): THREE.Mesh {
  const mesh = new THREE.Mesh(
    new THREE.CylinderGeometry(Math.max(0.003, rTop), Math.max(0.003, rBot), Math.max(0.004, h), radialSegments),
    material,
  );
  mesh.position.set(x, y, z);
  parent.add(mesh);
  return mesh;
}

function sphere(
  parent: THREE.Object3D,
  r: number,
  x: number,
  y: number,
  z: number,
  material: THREE.Material,
  sx = 1,
  sy = 1,
  sz = 1,
): THREE.Mesh {
  const mesh = new THREE.Mesh(new THREE.SphereGeometry(Math.max(0.005, r), 16, 12), material);
  mesh.position.set(x, y, z);
  mesh.scale.set(sx, sy, sz);
  parent.add(mesh);
  return mesh;
}

function rod(
  parent: THREE.Object3D,
  from: [number, number, number],
  to: [number, number, number],
  radius: number,
  material: THREE.Material,
  radialSegments = 10,
): THREE.Mesh {
  const a = new THREE.Vector3(from[0], from[1], from[2]);
  const b = new THREE.Vector3(to[0], to[1], to[2]);
  const dir = new THREE.Vector3().subVectors(b, a);
  const len = Math.max(0.005, dir.length());
  const mesh = new THREE.Mesh(
    new THREE.CylinderGeometry(radius, radius, len, radialSegments),
    material,
  );
  const mid = new THREE.Vector3().addVectors(a, b).multiplyScalar(0.5);
  mesh.position.set(mid.x, mid.y, mid.z);
  mesh.quaternion.setFromUnitVectors(new THREE.Vector3(0, 1, 0), dir.normalize());
  parent.add(mesh);
  return mesh;
}

/** 未说明具体物品的软装：按实际尺寸绘制的中性摆件。 */
function buildSoftDecor(group: THREE.Group, w: number, h: number, d: number, color: number) {
  const baseMat = mat(0xc9bfb0, 0.8, 0.02);
  const baseH = Math.min(0.04, h * 0.12);
  rbox(group, w, baseH, d, 0, baseH / 2, 0, baseMat, 0.01);
  rbox(group, w * 0.96, h - baseH, d * 0.96, 0, baseH + (h - baseH) / 2, 0, mat(color || 0x9cb39e, 0.86, 0.0), 0.03);
}

function buildCurtain(group: THREE.Group, w: number, h: number, d: number, style?: "drape" | "sheer") {
  const isDrape = style !== "sheer";
  const rodMat = mat(0x7a7e85, 0.38, 0.45);
  cyl(group, 0.012, 0.012, w + 0.06, 0, h + 0.012, 0, rodMat, 12).rotation.z = Math.PI / 2;

  const sheerMat = mat(0xfbf8f2, 0.92, 0.0, {
    transparent: true,
    opacity: isDrape ? 0.34 : 0.48,
    depthWrite: false,
  });
  rbox(group, w * 0.96, h, 0.014, 0, h / 2, d * 0.25, sheerMat, 0.004, 1);

  if (isDrape) {
    const panelW = Math.min(0.44, Math.max(0.2, w * 0.24));
    const pleats = 6;
    const pleatStep = panelW / pleats;
    const pleatR = pleatStep * 0.62;
    const drapeZ = -d * 0.16;
    const lightFabric = mat(0xd2c6b4, 0.94, 0.0);
    const deepFabric = mat(0xc2b49f, 0.95, 0.0);

    for (const dirX of [-1, 1] as const) {
      const outerEdgeX = dirX * (w / 2);
      for (let i = 0; i < pleats; i += 1) {
        const px = outerEdgeX - dirX * (pleatStep * (i + 0.5));
        const waveOffset = (i % 2 === 0 ? 1 : -1) * 0.014;
        const pleatMesh = cyl(
          group,
          pleatR,
          pleatR * 1.08,
          h,
          px,
          h / 2,
          drapeZ + waveOffset,
          i % 2 === 0 ? lightFabric : deepFabric,
          10,
        );
        pleatMesh.scale.set(0.92, 1, 1.15);
      }
    }
  }
}

function buildCoatRack(group: THREE.Group, w: number, h: number, d: number) {
  const r = Math.min(w, d) / 2;
  const wood = mat(0xa88762, 0.66, 0.02);
  const marble = mat(0xe9e5de, 0.38, 0.05);

  cyl(group, r * 0.72, r * 0.78, 0.036, 0, 0.018, 0, marble, 20);
  cyl(group, 0.02, 0.028, h - 0.06, 0, (h - 0.06) / 2 + 0.036, 0, wood, 12);
  for (let i = 0; i < 6; i += 1) {
    const ang = (i * Math.PI * 2) / 6;
    const hy = h - 0.12 - (i % 2) * 0.14;
    rod(group, [0, hy, 0], [Math.cos(ang) * r * 0.65, hy + 0.12, Math.sin(ang) * r * 0.65], 0.01, wood, 8);
  }
}

function buildWallDecor(group: THREE.Group, w: number, h: number, d: number, key: ProceduralModelKey, color: number) {
  if (key === "wall-art" || key === "wall-mirror") {
    const border = Math.min(0.03, w * 0.14, h * 0.14);
    rbox(group, w, h, Math.max(0.018, d * 0.85), 0, h / 2, d * 0.05, mat(color || 0x8f7355, 0.68, 0.05), 0.008, 2);
    if (key === "wall-mirror") {
      rbox(group, w - border * 2, h - border * 2, 0.008, 0, h / 2, -d * 0.42, mat(0xdfeaee, 0.1, 0.45), 0.004, 1);
    } else {
      rbox(group, w - border * 2, h - border * 2, 0.008, 0, h / 2, -d * 0.42, mat(0xf3ece0, 0.9, 0.0), 0.004, 1);
      rbox(group, w * 0.48, h * 0.48, 0.006, 0, h / 2, -d * 0.48, mat(0x9fb0a3, 0.92, 0.0), 0.004, 1);
    }
    return;
  }
  if (key === "wall-lamp") {
    rbox(group, w * 0.48, h * 0.48, Math.max(0.018, d * 0.22), 0, h / 2, d * 0.36, mat(0xb89a6a, 0.4, 0.6), 0.008);
    const shadeR = Math.min(w, d * 0.8) / 2;
    cyl(
      group,
      shadeR * 0.76,
      shadeR,
      h,
      0,
      h / 2,
      -d / 2 + shadeR,
      mat(color || 0xf3e3c3, 0.68, 0.0, { emissive: 0xffe2ad, emissiveIntensity: 0.45 }),
      18,
    );
    return;
  }
  // wall-shelf
  const shelfMat = mat(color || 0xb58f67, 0.68, 0.02);
  rbox(group, w, Math.max(0.028, h), d, 0, Math.max(0.028, h) / 2, 0, shelfMat, 0.008);
  // 置物架上点缀两本小书与小摆件
  rbox(group, 0.03, 0.16, d * 0.65, -w * 0.22, h + 0.08, 0, mat(0x6d7f6a, 0.82, 0.02), 0.004, 1);
  rbox(group, 0.026, 0.14, d * 0.62, -w * 0.18, h + 0.07, 0, mat(0xb9856c, 0.82, 0.02), 0.004, 1);
  sphere(group, 0.045, w * 0.2, h + 0.045, 0, mat(0xece4d8, 0.45, 0.05));
}

/** 透明部件（玻璃、纱帘）不投影，否则会投下实心阴影；多材质部件只要有不透明的部分就投影。 */
export function shouldCastShadow(mesh: THREE.Mesh): boolean {
  const materials = Array.isArray(mesh.material) ? mesh.material : [mesh.material];
  return materials.some((material) => !material.transparent);
}

function tagFurnitureGroup(
  group: THREE.Group,
  furnitureId: string,
  isOutside: boolean,
  disableCastShadow = false,
) {
  group.traverse((child: THREE.Object3D) => {
    child.userData.furnitureId = furnitureId;
    if (child instanceof THREE.Mesh) {
      child.castShadow = !disableCastShadow && shouldCastShadow(child);
      child.receiveShadow = true;
      if (isOutside && !Array.isArray(child.material)) {
        // 房间外家具保留真实 3D 造型，仅叠加醒目暖红提示色，不再退化为光秃红方块
        const m = child.material as THREE.MeshStandardMaterial & { color?: THREE.Color };
        if (m && "color" in m) {
          m.color = new THREE.Color(0xe59898);
        }
      }
    }
  });
}

/** 构建程序化 3D 家具模型：60 款参考模型，加上项目独有的品类。 */
export function createProceduralFurniture3D(
  item: FurnitureNode3D,
  options?: ProceduralFurnitureOptions,
): THREE.Group {
  const group = new THREE.Group();
  const w = Math.max(0.05, item.width);
  const h = Math.max(0.02, item.height);
  const d = Math.max(0.02, item.depth);
  const key = resolveProceduralModelKey(item);
  group.userData.proceduralModelKey = key;

  const entry = CATALOG_BY_KEY.get(key);
  if (entry) {
    buildReferenceModel(group, item, entry, options);
  } else {
    switch (key) {
      case "dining-set":
        buildDiningSet(group, w, h, d, { width: w, depth: d, color: "", seed: seedOf(item), envMap: options?.envMap });
        break;
      case "curtain":
        buildCurtain(group, w, h, d, item.curtainStyle);
        break;
      case "coat-rack":
        buildCoatRack(group, w, h, d);
        break;
      case "soft-decor":
        buildSoftDecor(group, w, h, d, item.color);
        break;
      default:
        buildWallDecor(group, w, h, d, key, item.color);
    }
  }

  tagFurnitureGroup(group, item.id, item.isOutside, key === "rug");
  return group;
}

/** 合并同材质的部件：参考模型部件多（钢琴近百个），逐个绘制会拖慢每一帧。 */
export function mergeFurnitureMeshes(group: THREE.Group): THREE.Group {
  group.updateMatrixWorld(true);
  const byMaterial = new Map<THREE.Material, THREE.Mesh[]>();
  group.traverse((child) => {
    if (!(child instanceof THREE.Mesh) || Array.isArray(child.material)) return;
    byMaterial.set(child.material, [...(byMaterial.get(child.material) ?? []), child]);
  });

  const merged = new THREE.Group();
  Object.assign(merged.userData, group.userData);
  for (const [material, meshes] of byMaterial) {
    const parts = meshes.map(({ geometry, matrixWorld }) =>
      (geometry.index ? geometry.toNonIndexed() : geometry.clone()).applyMatrix4(matrixWorld));
    const geometry = mergeGeometries(parts);
    parts.forEach((part) => part.dispose());
    if (!geometry) return group;
    const mesh = new THREE.Mesh(geometry, material);
    mesh.castShadow = meshes[0].castShadow;
    mesh.receiveShadow = meshes[0].receiveShadow;
    Object.assign(mesh.userData, meshes[0].userData);
    merged.add(mesh);
  }
  group.traverse((child) => {
    if (child instanceof THREE.Mesh) child.geometry.dispose();
  });
  return merged;
}
