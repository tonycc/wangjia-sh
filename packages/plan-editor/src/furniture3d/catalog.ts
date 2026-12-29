import type * as THREE from "./engine";
import { furnitureStyle } from "../internal/styles";
import type { Floorplan3dModelType } from "./models";

interface Point3D {
  x: number;
  y: number;
  z: number;
}

/** 待建模的家具：尺寸与位置以米为单位，y 轴向上；局部坐标中背面朝 +z。 */
export interface Furniture3DItem {
  id: string;
  categoryId: string;
  presetId: string;
  label?: string;
  position: Point3D;
  rotationY: number;
  width: number;
  depth: number;
  height: number;
  /** 没有参考模型的品类使用的主色。 */
  color: number;
  isWallMounted?: boolean;
  curtainStyle?: "drape" | "sheer";
}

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
  | "open_shower"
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

export const CATALOG_BY_KEY = new Map<ProceduralModelKey, ProceduralFurnitureCatalogItem>(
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
  item: Furniture3DItem,
  scene: {
    wallFaces: readonly { corners: readonly Point3D[]; normal: Point3D }[];
    openings: readonly { center: Point3D; width: number }[];
    furniture: readonly Furniture3DItem[];
  },
): boolean {
  const wallCategories = WALL_PART_CATEGORIES[item.categoryId];
  if (!wallCategories) return false;
  const range = WALL_PART_RANGE_M[item.categoryId];
  const conflicts = (other: Furniture3DItem) =>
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
 * 将 Furniture3DItem 解析为对应的程序化 3D 模型键：
 * 1) 目录款式（style:*）按款式取模型；
 * 2) 按 categoryId 锁定所属品类，仅在该品类允许的规则内按名称关键词细分（旧方案与自定义家具没有款式信息）；
 * 3) 最后按品类与真实尺寸取默认款，尺寸只选同一造型的大小档，不改变种类。
 */
export function resolveProceduralModelKey(item: Furniture3DItem): ProceduralModelKey {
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
      return item.presetId === "shower-open-1" ? "open_shower" : "shower";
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
