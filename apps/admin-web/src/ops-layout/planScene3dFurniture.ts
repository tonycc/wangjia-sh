import * as THREE from "three";
import { RoundedBoxGeometry } from "three/examples/jsm/geometries/RoundedBoxGeometry.js";
import type { FurnitureNode3D } from "./planScene3d";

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
  presetId: string;
  name: string;
  group: ProceduralFurnitureGroup;
  semanticCategory: string;
  widthMm: number;
  depthMm: number;
  heightMm: number;
  color: number;
}

export const PROCEDURAL_PRESET_PREFIX = "fp3d:";

/**
 * 完整收录 floorplan-3d 的 60 款程序化 3D 家具清单（6 大类：卧室 12、客厅 14、餐厨 11、卫浴 8、家电 9、书房·休闲 6）。
 */
export const PROCEDURAL_FURNITURE_3D_CATALOG: readonly ProceduralFurnitureCatalogItem[] = [
  // 卧室 (12)
  { key: "bed-180", presetId: "fp3d:bed-180", name: "双人床 1.8m", group: "卧室", semanticCategory: "bed", widthMm: 1800, depthMm: 2000, heightMm: 1000, color: 0xb9c5d3 },
  { key: "bed-150", presetId: "fp3d:bed-150", name: "双人床 1.5m", group: "卧室", semanticCategory: "bed", widthMm: 1500, depthMm: 2000, heightMm: 1000, color: 0xc2cbd6 },
  { key: "bed-single", presetId: "fp3d:bed-single", name: "单人床", group: "卧室", semanticCategory: "bed", widthMm: 1200, depthMm: 2000, heightMm: 950, color: 0xc8d2d9 },
  { key: "crib", presetId: "fp3d:crib", name: "婴儿床", group: "卧室", semanticCategory: "kids-bed", widthMm: 1250, depthMm: 700, heightMm: 900, color: 0xd9c3a5 },
  { key: "nightstand", presetId: "fp3d:nightstand", name: "床头柜", group: "卧室", semanticCategory: "nightstand", widthMm: 450, depthMm: 400, heightMm: 500, color: 0xc9ab84 },
  { key: "wardrobe", presetId: "fp3d:wardrobe", name: "衣柜", group: "卧室", semanticCategory: "wardrobe", widthMm: 2000, depthMm: 600, heightMm: 2200, color: 0xded6ca },
  { key: "wardrobe-small", presetId: "fp3d:wardrobe-small", name: "小衣柜", group: "卧室", semanticCategory: "wardrobe", widthMm: 1200, depthMm: 550, heightMm: 2200, color: 0xded6ca },
  { key: "dresser", presetId: "fp3d:dresser", name: "梳妆台", group: "卧室", semanticCategory: "dresser", widthMm: 1000, depthMm: 450, heightMm: 800, color: 0xd3b999 },
  { key: "desk", presetId: "fp3d:desk", name: "书桌", group: "卧室", semanticCategory: "desk", widthMm: 1200, depthMm: 600, heightMm: 750, color: 0xc9a882 },
  { key: "chair", presetId: "fp3d:chair", name: "椅子", group: "卧室", semanticCategory: "chair", widthMm: 450, depthMm: 480, heightMm: 850, color: 0xc6a682 },
  { key: "bookshelf", presetId: "fp3d:bookshelf", name: "书架", group: "卧室", semanticCategory: "bookshelf", widthMm: 800, depthMm: 300, heightMm: 1800, color: 0xb69572 },
  { key: "bay-cushion", presetId: "fp3d:bay-cushion", name: "飘窗垫", group: "卧室", semanticCategory: "soft-decor", widthMm: 520, depthMm: 1800, heightMm: 450, color: 0xd4c6b2 },

  // 客厅 (14)
  { key: "sofa-3", presetId: "fp3d:sofa-3", name: "三人沙发", group: "客厅", semanticCategory: "sofa", widthMm: 2400, depthMm: 900, heightMm: 850, color: 0x8ea39b },
  { key: "sofa-2", presetId: "fp3d:sofa-2", name: "双人沙发", group: "客厅", semanticCategory: "sofa", widthMm: 1700, depthMm: 880, heightMm: 850, color: 0x95a8a0 },
  { key: "sofa-corner", presetId: "fp3d:sofa-corner", name: "转角沙发", group: "客厅", semanticCategory: "sofa", widthMm: 2800, depthMm: 1700, heightMm: 850, color: 0x889d95 },
  { key: "sofa-1", presetId: "fp3d:sofa-1", name: "单人沙发", group: "客厅", semanticCategory: "lounge-chair", widthMm: 850, depthMm: 850, heightMm: 850, color: 0xa5b4a7 },
  { key: "beanbag", presetId: "fp3d:beanbag", name: "懒人沙发", group: "客厅", semanticCategory: "lounge-chair", widthMm: 800, depthMm: 800, heightMm: 700, color: 0xc5a88e },
  { key: "coffee-table", presetId: "fp3d:coffee-table", name: "茶几", group: "客厅", semanticCategory: "coffee-table", widthMm: 1300, depthMm: 650, heightMm: 420, color: 0xc8a984 },
  { key: "side-table", presetId: "fp3d:side-table", name: "边几", group: "客厅", semanticCategory: "side-table", widthMm: 500, depthMm: 500, heightMm: 550, color: 0xc9b08f },
  { key: "tv-cabinet", presetId: "fp3d:tv-cabinet", name: "电视柜", group: "客厅", semanticCategory: "tv-cabinet", widthMm: 2400, depthMm: 400, heightMm: 450, color: 0xa6896d },
  { key: "rug", presetId: "fp3d:rug", name: "地毯", group: "客厅", semanticCategory: "rug", widthMm: 2400, depthMm: 1700, heightMm: 20, color: 0xd9cfc0 },
  { key: "shoe-cabinet", presetId: "fp3d:shoe-cabinet", name: "鞋柜", group: "客厅", semanticCategory: "shoe-cabinet", widthMm: 1000, depthMm: 350, heightMm: 1100, color: 0xd5c7b4 },
  { key: "entry-cabinet", presetId: "fp3d:entry-cabinet", name: "玄关柜", group: "客厅", semanticCategory: "shoe-cabinet", widthMm: 1400, depthMm: 380, heightMm: 1100, color: 0xd2c3ae },
  { key: "floor-lamp", presetId: "fp3d:floor-lamp", name: "落地灯", group: "客厅", semanticCategory: "soft-decor", widthMm: 450, depthMm: 450, heightMm: 1600, color: 0xf4e4c4 },
  { key: "plant", presetId: "fp3d:plant", name: "绿植", group: "客厅", semanticCategory: "soft-decor", widthMm: 500, depthMm: 500, heightMm: 900, color: 0x5c8a5e },
  { key: "plant-large", presetId: "fp3d:plant-large", name: "大绿植", group: "客厅", semanticCategory: "soft-decor", widthMm: 700, depthMm: 700, heightMm: 1300, color: 0x4f7d52 },

  // 餐厨 (11)
  { key: "dining-table", presetId: "fp3d:dining-table", name: "餐桌", group: "餐厨", semanticCategory: "dining-table", widthMm: 1400, depthMm: 800, heightMm: 750, color: 0xc9a882 },
  { key: "dining-table-6", presetId: "fp3d:dining-table-6", name: "六人餐桌", group: "餐厨", semanticCategory: "dining-table", widthMm: 1800, depthMm: 900, heightMm: 750, color: 0xc4a17a },
  { key: "round-table", presetId: "fp3d:round-table", name: "圆桌", group: "餐厨", semanticCategory: "dining-table", widthMm: 1000, depthMm: 1000, heightMm: 750, color: 0xc9a882 },
  { key: "dining-chair", presetId: "fp3d:dining-chair", name: "餐椅", group: "餐厨", semanticCategory: "chair", widthMm: 450, depthMm: 480, heightMm: 850, color: 0xc8a984 },
  { key: "kitchen-island", presetId: "fp3d:kitchen-island", name: "岛台", group: "餐厨", semanticCategory: "kitchen-cabinet", widthMm: 1800, depthMm: 900, heightMm: 900, color: 0xebe6dd },
  { key: "bar-stool", presetId: "fp3d:bar-stool", name: "吧椅", group: "餐厨", semanticCategory: "chair", widthMm: 420, depthMm: 420, heightMm: 850, color: 0x9b8269 },
  { key: "kitchen-counter", presetId: "fp3d:kitchen-counter", name: "橱柜台面", group: "餐厨", semanticCategory: "kitchen-cabinet", widthMm: 1600, depthMm: 600, heightMm: 900, color: 0xf1eee8 },
  { key: "gas-stove", presetId: "fp3d:gas-stove", name: "燃气灶", group: "餐厨", semanticCategory: "stove", widthMm: 750, depthMm: 450, heightMm: 850, color: 0x2a2d32 },
  { key: "sink", presetId: "fp3d:sink", name: "水槽", group: "餐厨", semanticCategory: "sink", widthMm: 800, depthMm: 450, heightMm: 900, color: 0xb7bdc4 },
  { key: "fridge", presetId: "fp3d:fridge", name: "冰箱", group: "餐厨", semanticCategory: "refrigerator", widthMm: 700, depthMm: 700, heightMm: 1800, color: 0xcbd0d6 },
  { key: "sideboard", presetId: "fp3d:sideboard", name: "餐边柜", group: "餐厨", semanticCategory: "sideboard", widthMm: 1600, depthMm: 400, heightMm: 900, color: 0xcbb497 },

  // 卫浴 (8)
  { key: "toilet", presetId: "fp3d:toilet", name: "马桶", group: "卫浴", semanticCategory: "toilet", widthMm: 400, depthMm: 700, heightMm: 750, color: 0xf6f6f4 },
  { key: "vanity", presetId: "fp3d:vanity", name: "浴室柜", group: "卫浴", semanticCategory: "vanity", widthMm: 800, depthMm: 500, heightMm: 850, color: 0xebe8e2 },
  { key: "vanity-double", presetId: "fp3d:vanity-double", name: "双盆浴室柜", group: "卫浴", semanticCategory: "vanity", widthMm: 1200, depthMm: 500, heightMm: 850, color: 0xebe8e2 },
  { key: "shower", presetId: "fp3d:shower", name: "淋浴房", group: "卫浴", semanticCategory: "shower", widthMm: 900, depthMm: 900, heightMm: 2100, color: 0xcbe0eb },
  { key: "bathtub", presetId: "fp3d:bathtub", name: "浴缸", group: "卫浴", semanticCategory: "shower", widthMm: 1600, depthMm: 750, heightMm: 600, color: 0xf7f7f5 },
  { key: "washer", presetId: "fp3d:washer", name: "洗衣机", group: "卫浴", semanticCategory: "washing-machine", widthMm: 600, depthMm: 600, heightMm: 850, color: 0xe8ecef },
  { key: "water-heater", presetId: "fp3d:water-heater", name: "电热水器", group: "卫浴", semanticCategory: "storage-cabinet", widthMm: 800, depthMm: 450, heightMm: 800, color: 0xf2f3f5 },
  { key: "storage-cabinet", presetId: "fp3d:storage-cabinet", name: "储物柜", group: "卫浴", semanticCategory: "storage-cabinet", widthMm: 1000, depthMm: 400, heightMm: 900, color: 0xd8cfc2 },

  // 家电 (9)
  { key: "tv-65", presetId: "fp3d:tv-65", name: "65 寸电视", group: "家电", semanticCategory: "wall-tv", widthMm: 1450, depthMm: 80, heightMm: 830, color: 0x1f2326 },
  { key: "tv-55", presetId: "fp3d:tv-55", name: "55 寸电视", group: "家电", semanticCategory: "wall-tv", widthMm: 1230, depthMm: 80, heightMm: 700, color: 0x1f2326 },
  { key: "fridge-french", presetId: "fp3d:fridge-french", name: "对开门冰箱", group: "家电", semanticCategory: "refrigerator", widthMm: 910, depthMm: 700, heightMm: 1800, color: 0xc3c9d0 },
  { key: "floor-ac", presetId: "fp3d:floor-ac", name: "柜机空调", group: "家电", semanticCategory: "soft-decor", widthMm: 500, depthMm: 380, heightMm: 1800, color: 0xf0f1f3 },
  { key: "wall-ac", presetId: "fp3d:wall-ac", name: "挂机空调", group: "家电", semanticCategory: "wall-shelf", widthMm: 900, depthMm: 250, heightMm: 300, color: 0xf4f5f7 },
  { key: "dishwasher", presetId: "fp3d:dishwasher", name: "洗碗机", group: "家电", semanticCategory: "kitchen-cabinet", widthMm: 600, depthMm: 600, heightMm: 850, color: 0xd8dde2 },
  { key: "oven-tower", presetId: "fp3d:oven-tower", name: "蒸烤箱高柜", group: "家电", semanticCategory: "storage-cabinet", widthMm: 600, depthMm: 600, heightMm: 2100, color: 0xdad4ca },
  { key: "dryer", presetId: "fp3d:dryer", name: "烘干机", group: "家电", semanticCategory: "washing-machine", widthMm: 600, depthMm: 600, heightMm: 850, color: 0xe3e7eb },
  { key: "air-purifier", presetId: "fp3d:air-purifier", name: "空气净化器", group: "家电", semanticCategory: "soft-decor", widthMm: 400, depthMm: 300, heightMm: 600, color: 0xf2f3f5 },

  // 书房 · 休闲 (6)
  { key: "long-desk", presetId: "fp3d:long-desk", name: "长书桌", group: "书房 · 休闲", semanticCategory: "desk", widthMm: 1600, depthMm: 700, heightMm: 750, color: 0xbfa07b },
  { key: "office-chair", presetId: "fp3d:office-chair", name: "办公椅", group: "书房 · 休闲", semanticCategory: "chair", widthMm: 620, depthMm: 620, heightMm: 1000, color: 0x4b5159 },
  { key: "bookshelf-large", presetId: "fp3d:bookshelf-large", name: "大书架", group: "书房 · 休闲", semanticCategory: "bookshelf", widthMm: 1600, depthMm: 350, heightMm: 1800, color: 0xb18f6c },
  { key: "piano", presetId: "fp3d:piano", name: "立式钢琴", group: "书房 · 休闲", semanticCategory: "soft-decor", widthMm: 1500, depthMm: 600, heightMm: 1200, color: 0x1e2024 },
  { key: "treadmill", presetId: "fp3d:treadmill", name: "跑步机", group: "书房 · 休闲", semanticCategory: "soft-decor", widthMm: 800, depthMm: 1800, heightMm: 1400, color: 0x3b4048 },
  { key: "reading-chair", presetId: "fp3d:reading-chair", name: "阅读椅", group: "书房 · 休闲", semanticCategory: "lounge-chair", widthMm: 750, depthMm: 800, heightMm: 850, color: 0xb08a6c },
];

const CATALOG_BY_KEY = new Map<ProceduralModelKey, ProceduralFurnitureCatalogItem>(
  PROCEDURAL_FURNITURE_3D_CATALOG.map((entry) => [entry.key, entry]),
);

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
  rugWeave?: THREE.CanvasTexture | null;
}

/**
 * 将 FurnitureNode3D 解析为对应的程序化 3D 模型键：
 * 1) 优先匹配显式 presetId（fp3d:*）；
 * 2) 按 categoryId 锁定所属品类，仅在该品类允许的规则内按名称关键词细分；
 * 3) 最后按品类与真实尺寸自适应。
 */
export function resolveProceduralModelKey(item: FurnitureNode3D): ProceduralModelKey {
  const preset = item.presetId?.trim() ?? "";
  if (preset.startsWith(PROCEDURAL_PRESET_PREFIX)) {
    const rawKey = preset.slice(PROCEDURAL_PRESET_PREFIX.length) as ProceduralModelKey;
    if (CATALOG_BY_KEY.has(rawKey)) return rawKey;
  }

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
      return w >= 0.56 && d >= 0.56 ? "office-chair" : "dining-chair";
    case "bookshelf":
      return w >= 1.25 ? "bookshelf-large" : "bookshelf";
    case "sofa":
      if (w >= 2.4 && d >= 1.35) return "sofa-corner";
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
      return d >= 0.8 && w >= 1.4 ? "kitchen-island" : "kitchen-counter";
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
      return Math.max(w, d) >= 1.35 && item.height <= 0.9 ? "bathtub" : "shower";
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
// 材质与几何原语工具（借鉴 floorplan-3d：RoundedBox / Lathe / Tube / Rod）
// ============================================================================

function mat(
  color: number,
  roughness = 0.72,
  metalness = 0.03,
  extra: Record<string, unknown> = {},
): THREE.MeshStandardMaterial {
  return new THREE.MeshStandardMaterial({ color, roughness, metalness, ...extra });
}

function glassMat(color = 0xcbe2ee, opacity = 0.28): THREE.MeshPhysicalMaterial {
  return new THREE.MeshPhysicalMaterial({
    color,
    transparent: true,
    opacity,
    roughness: 0.1,
    metalness: 0.08,
  });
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

function lathe(
  parent: THREE.Object3D,
  profile: readonly [number, number][],
  x: number,
  y: number,
  z: number,
  material: THREE.Material,
  segments = 20,
): THREE.Mesh {
  const pts = profile.map(([rx, py]) => new THREE.Vector2(Math.max(0, rx), py));
  const mesh = new THREE.Mesh(new THREE.LatheGeometry(pts, segments), material);
  mesh.position.set(x, y, z);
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

function tube(
  parent: THREE.Object3D,
  points: readonly [number, number, number][],
  radius: number,
  material: THREE.Material,
  tubularSegments = 16,
): THREE.Mesh {
  const curve = new THREE.CatmullRomCurve3(
    points.map(([x, y, z]) => new THREE.Vector3(x, y, z)),
  );
  const mesh = new THREE.Mesh(new THREE.TubeGeometry(curve, tubularSegments, radius, 8, false), material);
  parent.add(mesh);
  return mesh;
}

function addLegs(
  parent: THREE.Object3D,
  w: number,
  d: number,
  legH: number,
  insetX: number,
  insetZ: number,
  rTop: number,
  rBot: number,
  material: THREE.Material,
  centerX = 0,
  centerZ = 0,
) {
  const lx = Math.max(0.02, w / 2 - insetX);
  const lz = Math.max(0.02, d / 2 - insetZ);
  for (const [px, pz] of [
    [-lx, -lz],
    [lx, -lz],
    [-lx, lz],
    [lx, lz],
  ]) {
    cyl(parent, rTop, rBot, legH, centerX + px, legH / 2, centerZ + pz, material, 10);
  }
}

function addDoorSeamAndHandles(
  parent: THREE.Object3D,
  w: number,
  h: number,
  d: number,
  yBottom: number,
  doors: number,
  handleColor = 0x6f7378,
) {
  const seamMat = mat(0x9b9082, 0.7, 0.05);
  const handleMat = mat(handleColor, 0.35, 0.6);
  const doorH = Math.max(0.02, h);
  const doorY = yBottom + doorH / 2;
  const frontZ = -d / 2 - 0.004;
  for (let i = 1; i < doors; i += 1) {
    const sx = -w / 2 + (w * i) / doors;
    rbox(parent, 0.008, doorH * 0.94, 0.006, sx, doorY, frontZ, seamMat, 0.002, 1);
  }
  const doorW = w / doors;
  const handleLen = Math.min(0.18, doorH * 0.24);
  for (let i = 0; i < doors; i += 1) {
    const center = -w / 2 + (i + 0.5) * doorW;
    const offset = i % 2 === 0 ? doorW * 0.34 : -doorW * 0.34;
    const hx = doors === 1 ? center + doorW * 0.32 : center + offset;
    rbox(parent, 0.012, handleLen, 0.018, hx, doorY, frontZ - 0.008, handleMat, 0.004, 2);
  }
}

// ============================================================================
// 各类 3D 家具程序化构建器（正面均朝向 -Z，背面朝向 +Z，底面贴地 y = 0）
// ============================================================================

function buildBed(group: THREE.Group, w: number, h: number, d: number, single: boolean, baseColor: number) {
  const oak = mat(0xc7a57e, 0.68, 0.02);
  const darkWood = mat(0x9e7d58, 0.72, 0.02);
  const headboardMat = mat(0xd8cfc2, 0.88, 0.0);
  const sheetMat = mat(0xf6f3ed, 0.9, 0.0);
  const quiltMat = mat(baseColor || 0xb9c5d3, 0.92, 0.0);
  const pillowMat = mat(0xffffff, 0.88, 0.0);

  // 严格按真实高度 h 推算各层高度；矮床（h < 0.6m，如榻榻米/地台床）省略床头板
  const hasHeadboard = h >= 0.6;
  const headT = hasHeadboard ? Math.min(0.11, d * 0.07) : 0;
  const pillowH = hasHeadboard ? Math.min(0.11, h * 0.14) : Math.min(0.1, h * 0.24);
  const sleepSurfaceH = hasHeadboard ? Math.min(0.48, h * 0.54) : Math.max(0.08, h - pillowH);
  const legH = Math.min(0.12, sleepSurfaceH * 0.24);
  const frameH = Math.min(0.16, sleepSurfaceH * 0.34);
  const mattH = Math.max(0.04, sleepSurfaceH - legH - frameH);
  const mattTop = legH + frameH + mattH;

  // 实木床腿 + 床框
  addLegs(group, w, d, legH, 0.08, 0.08, 0.026, 0.02, darkWood);
  rbox(group, w, frameH, d, 0, legH + frameH / 2, 0, oak, 0.016);

  // 靠背床头板（+Z 侧）+ 软包靠垫（总高严格不超过 h）
  if (hasHeadboard) {
    rbox(group, w, h, headT, 0, h / 2, d / 2 - headT / 2, oak, 0.02);
    const padBottom = mattTop + 0.02;
    const padTop = h - 0.03;
    const padH = padTop - padBottom;
    if (padH >= 0.05) {
      rbox(
        group,
        w * 0.92,
        padH,
        0.045,
        0,
        padBottom + padH / 2,
        d / 2 - headT - 0.016,
        headboardMat,
        0.024,
      );
    }
  }

  // 床垫
  const mattY = legH + frameH + mattH / 2;
  const mattD = d - headT - 0.04;
  rbox(group, w * 0.95, mattH, mattD, 0, mattY, -headT / 2, sheetMat, 0.04);

  // 被子（铺在床前 66% 区域）+ 翻折被边
  const quiltD = mattD * 0.66;
  const quiltZ = -d / 2 + quiltD / 2 + 0.03;
  const quiltH = Math.min(0.075, pillowH * 0.72);
  const quiltY = mattTop + quiltH * 0.35;
  rbox(group, w * 0.96, quiltH, quiltD, 0, quiltY, quiltZ, quiltMat, 0.032);
  const foldH = Math.min(0.036, pillowH * 0.34);
  rbox(group, w * 0.96, foldH, 0.16, 0, mattTop + quiltH * 0.62, quiltZ + quiltD / 2 - 0.06, sheetMat, 0.018);

  // 枕头（单人床 1 个，双人床 2 个）
  const pillowCount = single || w < 1.35 ? 1 : 2;
  const pW = Math.min(0.62, (w * 0.82 - (pillowCount - 1) * 0.08) / pillowCount);
  const pD = Math.min(0.38, d * 0.2);
  const pZ = d / 2 - headT - pD / 2 - 0.08;
  const pY = mattTop + pillowH / 2;
  for (let i = 0; i < pillowCount; i += 1) {
    const px = pillowCount === 1 ? 0 : (i === 0 ? -1 : 1) * (pW / 2 + 0.045);
    rbox(group, pW, pillowH, pD, px, pY, pZ, pillowMat, 0.045);
  }
}

function buildCrib(group: THREE.Group, w: number, h: number, d: number) {
  const wood = mat(0xdac1a0, 0.68, 0.02);
  const mattMat = mat(0xfbf8f2, 0.9, 0.0);
  const quiltMat = mat(0xc7d9cf, 0.92, 0.0);
  const railH = Math.max(0.55, h * 0.72);
  const legH = h * 0.24;
  const postR = 0.018;

  // 四角立柱
  for (const [px, pz] of [
    [-w / 2 + 0.03, -d / 2 + 0.03],
    [w / 2 - 0.03, -d / 2 + 0.03],
    [-w / 2 + 0.03, d / 2 - 0.03],
    [w / 2 - 0.03, d / 2 - 0.03],
  ]) {
    rbox(group, postR * 2, h, postR * 2, px, h / 2, pz, wood, 0.008);
  }

  // 底板与小床垫
  rbox(group, w - 0.06, 0.04, d - 0.06, 0, legH + 0.02, 0, wood, 0.01);
  rbox(group, w - 0.1, 0.1, d - 0.1, 0, legH + 0.09, 0, mattMat, 0.03);
  rbox(group, (w - 0.12) * 0.65, 0.04, d - 0.14, -w * 0.12, legH + 0.15, 0, quiltMat, 0.02);

  // 上下横杆
  for (const ry of [legH + 0.04, h - 0.03]) {
    rbox(group, w - 0.04, 0.032, 0.032, 0, ry, -d / 2 + 0.03, wood, 0.008);
    rbox(group, w - 0.04, 0.032, 0.032, 0, ry, d / 2 - 0.03, wood, 0.008);
    rbox(group, 0.032, 0.032, d - 0.04, -w / 2 + 0.03, ry, 0, wood, 0.008);
    rbox(group, 0.032, 0.032, d - 0.04, w / 2 - 0.03, ry, 0, wood, 0.008);
  }

  // 前后栅栏木条
  const barCount = Math.max(5, Math.round(w / 0.12));
  for (let i = 1; i < barCount; i += 1) {
    const bx = -w / 2 + 0.04 + ((w - 0.08) * i) / barCount;
    cyl(group, 0.008, 0.008, railH, bx, legH + railH / 2 + 0.02, -d / 2 + 0.03, wood, 8);
    cyl(group, 0.008, 0.008, railH, bx, legH + railH / 2 + 0.02, d / 2 - 0.03, wood, 8);
  }
}

function buildNightstand(group: THREE.Group, w: number, h: number, d: number) {
  const oak = mat(0xc9ab84, 0.7, 0.02);
  const darkWood = mat(0xa68761, 0.72, 0.02);
  const brass = mat(0xc8a96c, 0.35, 0.65);
  const legH = Math.min(0.1, h * 0.2);
  const bodyH = h - legH;

  addLegs(group, w, d, legH, 0.045, 0.045, 0.015, 0.011, darkWood);
  rbox(group, w, bodyH, d, 0, legH + bodyH / 2, 0, oak, 0.014);

  // 双抽屉面板 + 黄铜拉手
  const drawerH = (bodyH - 0.06) / 2;
  for (let i = 0; i < 2; i += 1) {
    const dy = legH + 0.03 + drawerH * (i + 0.5);
    rbox(group, w * 0.88, drawerH * 0.86, 0.016, 0, dy, -d / 2 - 0.006, mat(0xd2b58f, 0.68, 0.02), 0.006);
    cyl(group, 0.01, 0.01, 0.018, 0, dy, -d / 2 - 0.018, brass, 10);
  }

  // 顶部小暖光台灯
  cyl(group, 0.04, 0.052, 0.055, 0, h + 0.028, 0, brass, 14);
  const shadeR = Math.min(w, d) * 0.24;
  cyl(
    group,
    shadeR * 0.76,
    shadeR,
    0.14,
    0,
    h + 0.125,
    0,
    mat(0xfff3dc, 0.65, 0.0, { emissive: 0xffd99b, emissiveIntensity: 0.48 }),
    16,
  );
}

function buildWardrobe(group: THREE.Group, w: number, h: number, d: number) {
  const bodyMat = mat(0xe3dcd1, 0.78, 0.02);
  const doorMat = mat(0xede7dd, 0.72, 0.02);
  const plinthMat = mat(0xc7bfb2, 0.82, 0.02);
  const plinthH = 0.08;
  const mainH = Math.max(0.4, h - plinthH);

  rbox(group, w * 0.98, plinthH, d * 0.94, 0, plinthH / 2, 0.015, plinthMat, 0.006);
  rbox(group, w, mainH, d * 0.95, 0, plinthH + mainH / 2, d * 0.025, bodyMat, 0.012);

  // 多扇对开柜门 + 金属长拉手
  const doors = Math.max(2, Math.round(w / 0.5));
  const doorW = (w - 0.016) / doors;
  const handleMat = mat(0x6e7379, 0.35, 0.62);
  for (let i = 0; i < doors; i += 1) {
    const dx = -w / 2 + 0.008 + doorW * (i + 0.5);
    rbox(group, doorW - 0.008, mainH - 0.016, 0.022, dx, plinthH + mainH / 2, -d / 2 + 0.011, doorMat, 0.006);
    const hx = i % 2 === 0 ? dx + doorW * 0.36 : dx - doorW * 0.36;
    rbox(group, 0.012, Math.min(0.28, mainH * 0.16), 0.018, hx, plinthH + mainH * 0.48, -d / 2 - 0.009, handleMat, 0.004);
  }
}

function buildDresser(group: THREE.Group, w: number, h: number, d: number) {
  const oak = mat(0xd3b999, 0.68, 0.02);
  const legMat = mat(0xb3926c, 0.7, 0.02);
  const mirrorFrame = mat(0xc9ab76, 0.4, 0.5);

  // 高度 <= 0.8m（含内置 750mm/800mm 默认高度）直接作为台面高度，镜子架在台面上方；
  // 高度 >= 1.2m 时将镜子计入总高 h；0.8m ~ 1.2m 之间线性平滑过渡，避免任意高度处突变。
  const TABLE_ONLY_MAX_H = 0.8;
  const TOTAL_HEIGHT_START_H = 1.2;
  const TALL_TABLE_RATIO = 0.68;
  const defaultMirrorZone = Math.min(0.36, Math.max(0.2, w * 0.36));

  let tableH: number;
  let totalH: number;
  if (h <= TABLE_ONLY_MAX_H) {
    tableH = h;
    totalH = h + defaultMirrorZone;
  } else if (h >= TOTAL_HEIGHT_START_H) {
    totalH = h;
    tableH = h * TALL_TABLE_RATIO;
  } else {
    const t = (h - TABLE_ONLY_MAX_H) / (TOTAL_HEIGHT_START_H - TABLE_ONLY_MAX_H);
    const tableAtEnd = TOTAL_HEIGHT_START_H * TALL_TABLE_RATIO;
    const totalAtStart = TABLE_ONLY_MAX_H + defaultMirrorZone;
    tableH = TABLE_ONLY_MAX_H + (tableAtEnd - TABLE_ONLY_MAX_H) * t;
    totalH = totalAtStart + (TOTAL_HEIGHT_START_H - totalAtStart) * t;
  }

  const drawerH = Math.min(0.16, tableH * 0.22);
  const legH = Math.max(0.04, tableH - drawerH);

  addLegs(group, w, d, legH, 0.06, 0.06, 0.018, 0.013, legMat);
  rbox(group, w, drawerH, d, 0, legH + drawerH / 2, 0, oak, 0.014);
  addDoorSeamAndHandles(group, w * 0.94, drawerH * 0.75, d, legH + drawerH * 0.12, 2, 0xc9ab76);

  // 圆形梳妆镜（背侧 +Z），镜顶对齐 totalH
  const mirrorZone = Math.max(0.12, totalH - tableH);
  const stemGap = Math.min(0.08, mirrorZone * 0.16);
  const mirrorR = Math.max(0.04, Math.min(w * 0.28, (mirrorZone - stemGap) / 2));
  const mirrorY = totalH - mirrorR;
  const frameMesh = new THREE.Mesh(new THREE.CylinderGeometry(mirrorR, mirrorR, 0.022, 24), mirrorFrame);
  frameMesh.rotation.x = Math.PI / 2;
  frameMesh.position.set(0, mirrorY, d * 0.32);
  group.add(frameMesh);
  const glassMesh = new THREE.Mesh(
    new THREE.CylinderGeometry(mirrorR * 0.9, mirrorR * 0.9, 0.026, 24),
    mat(0xdfeaee, 0.1, 0.45),
  );
  glassMesh.rotation.x = Math.PI / 2;
  glassMesh.position.set(0, mirrorY, d * 0.315);
  group.add(glassMesh);
  const stemH = Math.max(0.02, mirrorY - mirrorR - tableH + 0.02);
  cyl(group, 0.014, 0.018, stemH, 0, tableH + stemH / 2, d * 0.32, mirrorFrame, 10);
}

function buildDesk(group: THREE.Group, w: number, h: number, d: number) {
  const topMat = mat(0xc9a882, 0.66, 0.02);
  const frameMat = mat(0x4b5057, 0.45, 0.4);
  const topT = 0.036;
  const legH = h - topT;

  // 桌面
  rbox(group, w, topT, d, 0, h - topT / 2, 0, topMat, 0.012);

  // 两侧口字钢架腿
  for (const sx of [-1, 1]) {
    const x = sx * (w / 2 - 0.05);
    rbox(group, 0.032, legH, 0.032, x, legH / 2, -d / 2 + 0.05, frameMat, 0.006);
    rbox(group, 0.032, legH, 0.032, x, legH / 2, d / 2 - 0.05, frameMat, 0.006);
    rbox(group, 0.032, 0.028, d - 0.1, x, 0.08, 0, frameMat, 0.006);
  }

  // 右侧抽屉柜（宽桌）
  if (w >= 1.15) {
    const cabW = Math.min(0.4, w * 0.28);
    const cabH = legH * 0.72;
    rbox(group, cabW, cabH, d * 0.86, w / 2 - cabW / 2 - 0.07, legH - cabH / 2, 0.01, mat(0xd8c3a5, 0.72, 0.02), 0.01);
  }

  // 桌上显示器 + 键盘
  const monW = Math.min(0.56, w * 0.42);
  const monH = monW * 0.56;
  const monZ = d * 0.24;
  rbox(group, 0.16, 0.012, 0.12, 0, h + 0.006, monZ, frameMat, 0.004);
  rbox(group, 0.03, 0.12, 0.025, 0, h + 0.06, monZ + 0.02, frameMat, 0.005);
  rbox(group, monW, monH, 0.022, 0, h + 0.1 + monH / 2, monZ, mat(0x23262b, 0.3, 0.2), 0.008);
  rbox(group, monW * 0.94, monH * 0.88, 0.008, 0, h + 0.1 + monH / 2, monZ - 0.01, mat(0x2d3a4a, 0.2, 0.1), 0.004);
  rbox(group, Math.min(0.36, w * 0.3), 0.012, 0.12, 0, h + 0.006, -d * 0.16, mat(0xd9dde2, 0.5, 0.1), 0.004);
}

function buildChair(group: THREE.Group, w: number, h: number, d: number, style: "dining" | "bar" | "office") {
  const legMat = mat(style === "dining" ? 0xb5916a : 0x3b4048, 0.45, style === "dining" ? 0.02 : 0.55);
  const seatMat = mat(style === "office" ? 0x454b54 : 0xdcc2a0, 0.8, 0.02);

  if (style === "office") {
    const seatH = Math.min(0.48, h * 0.48);
    // 五星脚轮底座
    cyl(group, 0.028, 0.028, seatH - 0.08, 0, (seatH - 0.08) / 2 + 0.06, 0, legMat, 12);
    for (let i = 0; i < 5; i += 1) {
      const ang = (i * Math.PI * 2) / 5;
      const r = Math.min(w, d) * 0.44;
      rod(group, [0, 0.07, 0], [Math.cos(ang) * r, 0.04, Math.sin(ang) * r], 0.016, legMat, 8);
      cyl(group, 0.022, 0.022, 0.036, Math.cos(ang) * r, 0.02, Math.sin(ang) * r, mat(0x24272c, 0.6, 0.1), 10);
    }
    // 坐垫 + 靠背 + 双扶手
    rbox(group, w * 0.76, 0.075, d * 0.72, 0, seatH, 0, seatMat, 0.028);
    const backH = Math.max(0.42, h - seatH - 0.04);
    rbox(group, w * 0.7, backH, 0.055, 0, seatH + backH / 2 + 0.04, d * 0.34, seatMat, 0.026);
    for (const sx of [-1, 1]) {
      rbox(group, 0.045, 0.03, d * 0.48, sx * w * 0.38, seatH + 0.18, 0.04, legMat, 0.012);
      rbox(group, 0.028, 0.18, 0.028, sx * w * 0.38, seatH + 0.09, 0.04, legMat, 0.008);
    }
    return;
  }

  if (style === "bar") {
    const seatH = Math.min(0.7, h * 0.78);
    addLegs(group, w * 0.85, d * 0.85, seatH, 0.02, 0.02, 0.013, 0.011, legMat);
    // 脚踏圈
    const ring = new THREE.Mesh(new THREE.TorusGeometry(Math.min(w, d) * 0.32, 0.01, 8, 20), legMat);
    ring.rotation.x = Math.PI / 2;
    ring.position.y = seatH * 0.35;
    group.add(ring);
    cyl(group, w * 0.44, w * 0.42, 0.06, 0, seatH, 0, seatMat, 20);
    rbox(group, w * 0.76, h - seatH, 0.045, 0, seatH + (h - seatH) / 2, d * 0.36, seatMat, 0.02);
    return;
  }

  // 餐椅 / 常规椅
  const seatH = Math.min(0.45, h * 0.52);
  addLegs(group, w, d, seatH, 0.04, 0.04, 0.016, 0.012, legMat);
  rbox(group, w * 0.92, 0.046, d * 0.88, 0, seatH, 0, seatMat, 0.018);
  const backH = Math.max(0.32, h - seatH);
  rbox(group, w * 0.9, backH, 0.04, 0, seatH + backH / 2, d / 2 - 0.03, mat(0xc8a982, 0.7, 0.02), 0.016);
}

function buildBookshelf(group: THREE.Group, w: number, h: number, d: number) {
  const wood = mat(0xb69572, 0.7, 0.02);
  const backMat = mat(0xcab090, 0.78, 0.02);
  const thick = 0.026;

  // 外框 + 背板（+Z）
  rbox(group, thick, h, d, -w / 2 + thick / 2, h / 2, 0, wood, 0.006);
  rbox(group, thick, h, d, w / 2 - thick / 2, h / 2, 0, wood, 0.006);
  rbox(group, w, thick, d, 0, h - thick / 2, 0, wood, 0.006);
  rbox(group, w, thick * 1.4, d, 0, thick * 0.7, 0, wood, 0.006);
  rbox(group, w - thick, h - thick, 0.014, 0, h / 2, d / 2 - 0.01, backMat, 0.004);

  // 竖向隔板（大书架分列）
  const cols = Math.max(1, Math.round(w / 0.55));
  for (let c = 1; c < cols; c += 1) {
    const cx = -w / 2 + (w * c) / cols;
    rbox(group, 0.02, h - thick * 2, d - 0.02, cx, h / 2, -0.005, wood, 0.004);
  }

  // 层板与彩色装饰书脊
  const shelves = Math.max(3, Math.round(h / 0.36));
  const bookColors = [0x8b5e3c, 0x4f6d7a, 0xa86454, 0x6b7f5e, 0xd4a373, 0x5c6b73];
  for (let s = 1; s < shelves; s += 1) {
    const sy = (h * s) / shelves;
    rbox(group, w - thick * 2, 0.022, d - 0.02, 0, sy, -0.005, wood, 0.004);
    const colW = (w - thick * 2) / cols;
    for (let c = 0; c < cols; c += 1) {
      const bx = -w / 2 + thick + colW * (c + 0.25);
      const bh = Math.min(0.24, (h / shelves) * 0.65);
      rbox(group, colW * 0.36, bh, d * 0.68, bx, sy + 0.011 + bh / 2, 0.01, mat(bookColors[(s + c) % bookColors.length], 0.82, 0.02), 0.006);
    }
  }
}

function buildBayCushion(group: THREE.Group, w: number, h: number, d: number, color: number) {
  const baseMat = mat(0xece6dc, 0.82, 0.02);
  const padMat = mat(color || 0xd4c6b2, 0.92, 0.0);
  const pillowMat = mat(0xb59c80, 0.9, 0.0);
  const padH = Math.min(0.12, h * 0.32);
  const baseH = Math.max(0.06, h - padH);

  rbox(group, w, baseH, d, 0, baseH / 2, 0, baseMat, 0.012);
  rbox(group, w * 0.98, padH, d * 0.98, 0, baseH + padH / 2, 0, padMat, 0.035);
  // 两个软靠枕
  const alongZ = d >= w;
  for (const dir of [-1, 1]) {
    const px = alongZ ? 0 : dir * w * 0.34;
    const pz = alongZ ? dir * d * 0.34 : 0;
    rbox(group, 0.26, 0.24, 0.14, px, baseH + padH + 0.11, pz, pillowMat, 0.05);
  }
}

function buildSofa(
  group: THREE.Group,
  w: number,
  h: number,
  d: number,
  variant: "3" | "2" | "1" | "corner",
  color: number,
) {
  const fabric = mat(color || 0x8ea39b, 0.92, 0.0);
  const cushionFabric = mat(color ? Math.min(0xffffff, color + 0x0a0a0a) : 0x99aea6, 0.9, 0.0);
  const legMat = mat(0x6e5842, 0.65, 0.05);
  const pillowMat = mat(0xe8dfd1, 0.9, 0.0);

  const legH = 0.09;
  const seatH = Math.min(0.42, h * 0.5);
  const armW = Math.min(0.18, w * 0.14);
  const backT = Math.min(0.2, d * 0.22);

  if (variant === "corner") {
    // L 型转角沙发：主座沿 X，贵妃榻在右侧向 -Z 延伸
    const mainD = Math.min(0.95, d * 0.56);
    const mainZ = d / 2 - mainD / 2;
    const chaiseW = Math.min(1.0, w * 0.38);
    const chaiseX = w / 2 - chaiseW / 2;

    // 主座底座四角腿按 mainZ 居中，贵妃榻前端单独配两条腿
    addLegs(group, w, mainD, legH, 0.08, 0.08, 0.02, 0.015, legMat, 0, mainZ);
    const chaiseLegHalfX = Math.max(0.02, chaiseW / 2 - 0.08);
    const chaiseFrontZ = -d / 2 + 0.08;
    cyl(group, 0.02, 0.015, legH, chaiseX - chaiseLegHalfX, legH / 2, chaiseFrontZ, legMat, 10);
    cyl(group, 0.02, 0.015, legH, chaiseX + chaiseLegHalfX, legH / 2, chaiseFrontZ, legMat, 10);
    // 主体底座 + 靠背 + 左扶手
    rbox(group, w, seatH - legH, mainD, 0, legH + (seatH - legH) / 2, mainZ, fabric, 0.03);
    rbox(group, w, h - legH, backT, 0, legH + (h - legH) / 2, d / 2 - backT / 2, fabric, 0.045);
    rbox(group, armW, seatH + 0.18 - legH, mainD, -w / 2 + armW / 2, legH + (seatH + 0.18 - legH) / 2, mainZ, fabric, 0.04);
    rbox(group, armW, seatH + 0.18 - legH, d, w / 2 - armW / 2, legH + (seatH + 0.18 - legH) / 2, 0, fabric, 0.04);

    // 贵妃榻延伸段
    rbox(group, chaiseW, seatH - legH, d, chaiseX, legH + (seatH - legH) / 2, 0, fabric, 0.03);
    // 坐垫
    const mainSeatW = w - armW - chaiseW;
    rbox(group, mainSeatW * 0.48, 0.13, mainD - backT, -w / 2 + armW + mainSeatW * 0.25, seatH + 0.04, mainZ - backT / 2, cushionFabric, 0.04);
    rbox(group, mainSeatW * 0.48, 0.13, mainD - backT, -w / 2 + armW + mainSeatW * 0.75, seatH + 0.04, mainZ - backT / 2, cushionFabric, 0.04);
    rbox(group, chaiseW - armW * 1.1, 0.13, d - backT - 0.04, chaiseX - armW * 0.45, seatH + 0.04, -backT / 2, cushionFabric, 0.045);
    // 靠包
    for (const bx of [-w * 0.28, 0, w * 0.28]) {
      rbox(group, w * 0.24, h * 0.36, 0.15, bx, seatH + h * 0.22, d / 2 - backT - 0.06, pillowMat, 0.05);
    }
    return;
  }

  addLegs(group, w, d, legH, 0.07, 0.07, 0.02, 0.015, legMat);
  // 底座 + 靠背 + 左右扶手
  rbox(group, w, seatH - legH, d, 0, legH + (seatH - legH) / 2, 0, fabric, 0.03);
  rbox(group, w, h - legH, backT, 0, legH + (h - legH) / 2, d / 2 - backT / 2, fabric, 0.045);
  const armH = seatH + 0.18 - legH;
  rbox(group, armW, armH, d, -w / 2 + armW / 2, legH + armH / 2, 0, fabric, 0.04);
  rbox(group, armW, armH, d, w / 2 - armW / 2, legH + armH / 2, 0, fabric, 0.04);

  // 分段坐垫 + 靠枕
  const seats = variant === "3" ? 3 : variant === "2" ? 2 : 1;
  const innerW = Math.max(0.2, w - armW * 2);
  const segW = innerW / seats;
  const seatD = Math.max(0.2, d - backT - 0.02);
  for (let i = 0; i < seats; i += 1) {
    const sx = -innerW / 2 + segW * (i + 0.5);
    rbox(group, segW - 0.02, 0.13, seatD, sx, seatH + 0.04, -backT / 2, cushionFabric, 0.045);
    rbox(group, segW * 0.84, h * 0.34, 0.14, sx, seatH + h * 0.22, d / 2 - backT - 0.06, pillowMat, 0.05);
  }
}

function buildBeanbag(group: THREE.Group, w: number, h: number, d: number, color: number) {
  const fabric = mat(color || 0xc5a88e, 0.94, 0.0);
  const r = Math.min(w, d) * 0.48;
  sphere(group, r, 0, h * 0.36, 0, fabric, w / (2 * r), (h * 0.72) / (2 * r), d / (2 * r));
  sphere(group, r * 0.65, 0, h * 0.68, d * 0.18, fabric, 0.95, 0.8, 0.7);
}

function buildReadingChair(group: THREE.Group, w: number, h: number, d: number, color: number) {
  const wood = mat(0xa8845e, 0.65, 0.02);
  const leather = mat(color || 0xb08a6c, 0.62, 0.05);
  const seatH = Math.min(0.42, h * 0.48);

  // 倾斜木腿 + 扶手框
  addLegs(group, w * 0.9, d * 0.88, seatH, 0.04, 0.04, 0.018, 0.013, wood);
  for (const sx of [-1, 1]) {
    rbox(group, 0.04, 0.036, d * 0.82, sx * (w / 2 - 0.03), seatH + 0.16, 0, wood, 0.012);
    rbox(group, 0.032, 0.18, 0.032, sx * (w / 2 - 0.03), seatH + 0.08, -d * 0.34, wood, 0.008);
    rbox(group, 0.032, 0.22, 0.032, sx * (w / 2 - 0.03), seatH + 0.1, d * 0.34, wood, 0.008);
  }
  // 饱满软包坐垫与微倾靠背
  rbox(group, w * 0.82, 0.12, d * 0.76, 0, seatH + 0.04, -0.02, leather, 0.045);
  const back = rbox(group, w * 0.8, h * 0.46, 0.12, 0, seatH + h * 0.28, d * 0.28, leather, 0.045);
  back.rotation.x = 0.2;
}

function buildCoffeeTable(group: THREE.Group, w: number, h: number, d: number) {
  const topMat = mat(0xd3b691, 0.58, 0.04);
  const legMat = mat(0x52575e, 0.42, 0.45);
  const shelfMat = mat(0xc4a47e, 0.68, 0.02);
  const topT = 0.036;

  rbox(group, w, topT, d, 0, h - topT / 2, 0, topMat, 0.024);
  rbox(group, w * 0.86, 0.022, d * 0.76, 0, h * 0.34, 0, shelfMat, 0.014);
  addLegs(group, w, d, h - topT, 0.08, 0.08, 0.016, 0.012, legMat);
  // 托盘与茶杯摆件
  cyl(group, 0.11, 0.1, 0.016, -w * 0.18, h + 0.008, 0, mat(0xebe5dc, 0.5, 0.05), 18);
  cyl(group, 0.035, 0.03, 0.06, -w * 0.18, h + 0.04, 0, mat(0xf7f5f0, 0.35, 0.05), 12);
}

function buildSideTable(group: THREE.Group, w: number, h: number, d: number) {
  const topMat = mat(0xd8c2a4, 0.52, 0.04);
  const metal = mat(0x5a5e66, 0.35, 0.6);

  // 宽深相差较大时用矩形几面，占满实际尺寸
  if (Math.min(w, d) < Math.max(w, d) * 0.9) {
    const topT = 0.03;
    rbox(group, w, topT, d, 0, h - topT / 2, 0, topMat, 0.012);
    addLegs(group, w, d, h - topT, 0.04, 0.04, 0.014, 0.011, metal);
    return;
  }

  const r = Math.min(w, d) / 2;
  cyl(group, r, r, 0.03, 0, h - 0.015, 0, topMat, 24);
  cyl(group, 0.018, 0.022, h - 0.05, 0, (h - 0.05) / 2 + 0.02, 0, metal, 12);
  cyl(group, r * 0.62, r * 0.66, 0.022, 0, 0.011, 0, metal, 20);
}

/** 未说明具体物品的软装：按实际尺寸绘制的中性摆件。 */
function buildSoftDecor(group: THREE.Group, w: number, h: number, d: number, color: number) {
  const baseMat = mat(0xc9bfb0, 0.8, 0.02);
  const baseH = Math.min(0.04, h * 0.12);
  rbox(group, w, baseH, d, 0, baseH / 2, 0, baseMat, 0.01);
  rbox(group, w * 0.96, h - baseH, d * 0.96, 0, baseH + (h - baseH) / 2, 0, mat(color || 0x9cb39e, 0.86, 0.0), 0.03);
}

function buildTvCabinet(group: THREE.Group, w: number, h: number, d: number) {
  const bodyMat = mat(0xb59674, 0.68, 0.02);
  const topMat = mat(0xece7df, 0.45, 0.04);
  const legMat = mat(0x4b4f56, 0.4, 0.55);
  const legH = Math.min(0.12, h * 0.28);
  const bodyH = h - legH - 0.025;

  addLegs(group, w, d, legH, 0.1, 0.06, 0.016, 0.012, legMat);
  rbox(group, w, bodyH, d, 0, legH + bodyH / 2, 0, bodyMat, 0.014);
  rbox(group, w + 0.01, 0.025, d + 0.01, 0, h - 0.0125, 0, topMat, 0.008);
  // 抽屉分隔线与拉手
  const sections = Math.max(2, Math.round(w / 0.55));
  addDoorSeamAndHandles(group, w * 0.96, bodyH * 0.85, d, legH + bodyH * 0.08, sections, 0xc7a86b);
}

function buildRug(group: THREE.Group, w: number, h: number, d: number, rugWeave?: THREE.CanvasTexture | null) {
  const rugH = Math.max(0.014, Math.min(0.024, h));
  const baseRim = new THREE.Mesh(
    new THREE.PlaneGeometry(w + 0.04, d + 0.04),
    new THREE.MeshBasicMaterial({ color: 0x5c4c38, transparent: true, opacity: 0.18, depthWrite: false }),
  );
  baseRim.rotation.x = -Math.PI / 2;
  baseRim.position.y = 0.004;
  group.add(baseRim);

  const rugMat = mat(rugWeave ? 0xffffff : 0xbda789, 0.96, 0.0, { map: rugWeave ?? null });
  rbox(group, w, rugH, d, 0, rugH / 2 + 0.004, 0, rugMat, 0.006, 2);

  const borderW = Math.min(0.055, Math.min(w, d) * 0.06);
  const borderH = rugH + 0.003;
  const borderMat = mat(0xa48c6d, 0.94, 0.0);
  rbox(group, w, borderH, borderW, 0, borderH / 2 + 0.004, -d / 2 + borderW / 2, borderMat, 0.003, 1);
  rbox(group, w, borderH, borderW, 0, borderH / 2 + 0.004, d / 2 - borderW / 2, borderMat, 0.003, 1);
  const innerD = Math.max(0.02, d - borderW * 2);
  rbox(group, borderW, borderH, innerD, -w / 2 + borderW / 2, borderH / 2 + 0.004, 0, borderMat, 0.003, 1);
  rbox(group, borderW, borderH, innerD, w / 2 - borderW / 2, borderH / 2 + 0.004, 0, borderMat, 0.003, 1);
}

function buildCabinet(
  group: THREE.Group,
  w: number,
  h: number,
  d: number,
  color: number,
  withTopNiche = false,
) {
  const bodyMat = mat(color || 0xd5c7b4, 0.72, 0.02);
  const topMat = mat(0xefeae2, 0.55, 0.02);
  const legH = Math.min(0.1, h * 0.12);
  const bodyH = h - legH - 0.025;

  addLegs(group, w, d, legH, 0.06, 0.05, 0.015, 0.012, mat(0x7c6852, 0.65, 0.05));
  rbox(group, w, bodyH, d, 0, legH + bodyH / 2, 0, bodyMat, 0.012);
  rbox(group, w + 0.01, 0.025, d + 0.01, 0, h - 0.0125, 0, topMat, 0.008);

  const doors = Math.max(2, Math.round(w / 0.45));
  addDoorSeamAndHandles(group, w * 0.96, bodyH * 0.88, d, legH + bodyH * 0.06, doors);

  if (withTopNiche) {
    // 玄关/餐边台面小装饰花瓶
    lathe(
      group,
      [
        [0, 0],
        [0.045, 0],
        [0.058, 0.07],
        [0.032, 0.14],
        [0.038, 0.18],
      ],
      -w * 0.28,
      h,
      0,
      mat(0xe7dfd3, 0.42, 0.04),
      16,
    );
  }
}

function buildFloorLamp(group: THREE.Group, w: number, h: number, d: number) {
  const r = Math.min(w, d) / 2;
  const brass = mat(0xc2a167, 0.34, 0.68);
  const shadeMat = mat(0xfff4df, 0.65, 0.0, { emissive: 0xffdc9f, emissiveIntensity: 0.45 });

  cyl(group, r * 0.75, r * 0.82, 0.03, 0, 0.015, 0, mat(0x3a3d42, 0.45, 0.5), 20);
  cyl(group, 0.014, 0.016, h * 0.8, 0, h * 0.4 + 0.03, 0, brass, 12);
  const shadeH = Math.min(0.32, h * 0.22);
  cyl(group, r * 0.68, r * 0.92, shadeH, 0, h - shadeH / 2, 0, shadeMat, 20);
}

function buildPlant(group: THREE.Group, w: number, h: number, d: number, large: boolean) {
  const r = Math.min(w, d) / 2;
  const potH = Math.min(large ? 0.36 : 0.26, h * 0.34);
  const potMat = mat(0xe5ddd0, 0.72, 0.02);
  const soilMat = mat(0x4b3c2d, 0.95, 0.0);
  const stemMat = mat(0x5d4b37, 0.85, 0.0);
  const leafDark = mat(0x4a784e, 0.78, 0.02);
  const leafLight = mat(0x639464, 0.74, 0.02);

  // 旋转体花盆 + 土壤
  lathe(
    group,
    [
      [0, 0],
      [r * 0.46, 0],
      [r * 0.62, potH * 0.75],
      [r * 0.66, potH],
      [r * 0.56, potH],
      [r * 0.54, potH * 0.88],
    ],
    0,
    0,
    0,
    potMat,
    18,
  );
  cyl(group, r * 0.52, r * 0.48, 0.02, 0, potH * 0.9, 0, soilMat, 14);

  // 主干与多簇叶片
  const crownBase = potH * 0.92;
  const stemTop = h * 0.76;
  cyl(group, 0.014, 0.022, stemTop - crownBase, 0, (crownBase + stemTop) / 2, 0, stemMat, 10);

  const leafCount = large ? 8 : 5;
  for (let i = 0; i < leafCount; i += 1) {
    const ang = (i * Math.PI * 2) / leafCount + (i % 2) * 0.3;
    const rad = r * (0.42 + (i % 3) * 0.16);
    const ly = crownBase + (h - crownBase) * (0.35 + (i / leafCount) * 0.55);
    const lx = Math.cos(ang) * rad;
    const lz = Math.sin(ang) * rad;
    rod(group, [0, crownBase + (ly - crownBase) * 0.4, 0], [lx, ly, lz], 0.008, stemMat, 6);
    sphere(group, r * (large ? 0.34 : 0.38), lx, ly, lz, i % 2 === 0 ? leafDark : leafLight, 1.1, 0.55, 0.9);
  }
  sphere(group, r * 0.36, 0, h * 0.86, 0, leafLight, 1.0, 0.8, 1.0);
}

interface DiningSetLayout {
  tableW: number;
  tableD: number;
  chairs: { x: number; z: number; rotationY: number; width: number; depth: number }[];
}

/** 由占地尺寸反推桌面与餐椅位置：椅背外沿与占地边界对齐，椅面收进桌下。 */
function layoutDiningSet(w: number, d: number): DiningSetLayout {
  const chairSize = 0.44;
  const minTable = 0.6;
  const pullOut = 0.36;
  const roomy = minTable + pullOut * 2;

  // 放不下四面餐椅时，只在能放下的方向摆；都放不下时沿较长方向收紧
  const tight = w < roomy && d < roomy;
  const chairsOnX = w >= roomy || (tight && w > d);
  const chairsOnZ = d >= roomy || (tight && w <= d);
  const pullOutFor = (span: number) => Math.min(pullOut, Math.max(span * 0.12, (span - minTable) / 2));
  const tableW = chairsOnX ? w - pullOutFor(w) * 2 : w;
  const tableD = chairsOnZ ? d - pullOutFor(d) * 2 : d;

  const chairs: DiningSetLayout["chairs"] = [];
  const addPair = (axis: "x" | "z", single: boolean) => {
    const span = axis === "x" ? w : d;
    const edge = axis === "x" ? tableD : tableW;
    const depth = Math.min(chairSize, span * 0.46);
    const count = single ? 1 : Math.min(4, Math.max(1, Math.floor(edge / chairSize)));
    const width = Math.min(chairSize, edge / count);
    const offset = (span - depth) / 2;
    for (let i = 0; i < count; i += 1) {
      const t = (i - (count - 1) / 2) * (edge / count);
      for (const dir of [-1, 1]) {
        chairs.push(
          axis === "x"
            ? { x: dir * offset, z: t, rotationY: (dir * Math.PI) / 2, width, depth }
            : { x: t, z: dir * offset, rotationY: dir === 1 ? 0 : Math.PI, width, depth },
        );
      }
    }
  };
  // 四面都有餐椅时，桌子两端各放一把
  const both = chairsOnX && chairsOnZ;
  if (chairsOnX) addPair("x", both && tableD < tableW);
  if (chairsOnZ) addPair("z", both && tableD >= tableW);
  return { tableW, tableD, chairs };
}

function buildDiningTable(group: THREE.Group, w: number, h: number, d: number, round: boolean, withChairs: boolean) {
  const oak = mat(0xd4b58e, 0.65, 0.02);
  const legMat = mat(0xbe9c74, 0.7, 0.02);
  const tableH = Math.min(0.78, Math.max(0.68, h));
  const topT = 0.042;
  const { tableW, tableD, chairs } = withChairs ? layoutDiningSet(w, d) : { tableW: w, tableD: d, chairs: [] };

  if (round) {
    const r = Math.min(tableW, tableD) / 2;
    cyl(group, r, r, topT, 0, tableH - topT / 2, 0, oak, 28);
    // 十字中心实木柱脚
    cyl(group, 0.055, 0.075, tableH - topT, 0, (tableH - topT) / 2, 0, legMat, 16);
    cyl(group, r * 0.52, r * 0.56, 0.03, 0, 0.015, 0, legMat, 20);
  } else {
    rbox(group, tableW, topT, tableD, 0, tableH - topT / 2, 0, oak, 0.018);
    addLegs(group, tableW, tableD, tableH - topT, 0.08, 0.08, 0.024, 0.018, legMat);
  }

  // 餐桌中心果盘
  lathe(
    group,
    [
      [0, 0],
      [0.06, 0],
      [0.11, 0.036],
      [0.102, 0.04],
      [0.055, 0.012],
    ],
    0,
    tableH,
    0,
    mat(0xf5f0e7, 0.45, 0.04),
    18,
  );

  for (const chair of chairs) {
    const holder = new THREE.Group();
    buildChair(holder, chair.width, 0.82, chair.depth, "dining");
    holder.position.set(chair.x, 0, chair.z);
    holder.rotation.y = chair.rotationY;
    group.add(holder);
  }
}

function buildKitchenCounter(
  group: THREE.Group,
  w: number,
  h: number,
  d: number,
  variant: "counter" | "island" | "stove" | "sink",
) {
  const cabMat = mat(variant === "island" ? 0xe4dfd6 : 0xf1eee8, 0.72, 0.02);
  const topMat = mat(0xf8f6f2, 0.42, 0.04);
  const plinthMat = mat(0xc7c2b9, 0.8, 0.02);
  const plinthH = 0.08;
  const topT = 0.042;
  const bodyH = Math.max(0.2, h - plinthH - topT);

  rbox(group, w * 0.98, plinthH, d * 0.92, 0, plinthH / 2, 0.02, plinthMat, 0.005);
  rbox(group, w, bodyH, d * 0.96, 0, plinthH + bodyH / 2, 0, cabMat, 0.01);
  rbox(group, w + 0.02, topT, d + 0.02, 0, h - topT / 2, 0, topMat, 0.01);

  const doors = Math.max(2, Math.round(w / 0.55));
  addDoorSeamAndHandles(group, w * 0.96, bodyH * 0.86, d * 0.96, plinthH + bodyH * 0.07, doors);

  if (variant === "stove") {
    rbox(group, w * 0.78, 0.018, d * 0.68, 0, h + 0.009, 0, mat(0x23262b, 0.2, 0.25), 0.008);
    const burnerMat = mat(0x474c54, 0.42, 0.45);
    for (const bx of [-w * 0.2, w * 0.2]) {
      const br = Math.min(w, d) * 0.16;
      cyl(group, br, br * 1.08, 0.014, bx, h + 0.022, 0, burnerMat, 16);
      cyl(group, br * 0.45, br * 0.5, 0.02, bx, h + 0.026, 0, mat(0x1b1d21, 0.5, 0.3), 12);
    }
  } else if (variant === "sink") {
    const steel = mat(0xb8bec6, 0.3, 0.6);
    rbox(group, w * 0.78, 0.014, d * 0.64, 0, h + 0.006, 0, steel, 0.006);
    rbox(group, w * 0.68, 0.016, d * 0.52, 0, h + 0.008, 0, mat(0x889099, 0.35, 0.5), 0.008);
    // 鹅颈弯曲龙头
    tube(
      group,
      [
        [0, h, d * 0.34],
        [0, h + 0.16, d * 0.34],
        [0, h + 0.24, d * 0.24],
        [0, h + 0.2, d * 0.14],
      ],
      0.012,
      steel,
      14,
    );
  }
}

function buildFridge(group: THREE.Group, w: number, h: number, d: number, frenchDoor: boolean) {
  const bodyMat = mat(frenchDoor ? 0xc2c8cf : 0xcfd4da, 0.34, 0.3);
  const seamMat = mat(0x7c838c, 0.45, 0.35);
  const handleMat = mat(0x98a0a8, 0.28, 0.65);

  rbox(group, w, h, d, 0, h / 2, 0, bodyMat, 0.022);
  // 水平分门缝
  const splitY = frenchDoor ? h * 0.38 : h * 0.44;
  rbox(group, w * 0.98, 0.012, 0.01, 0, splitY, -d / 2 - 0.003, seamMat, 0.003, 1);

  if (frenchDoor) {
    // 对开门竖缝 + 双侧竖直长拉手
    rbox(group, 0.012, h * 0.96, 0.01, 0, h / 2, -d / 2 - 0.003, seamMat, 0.003, 1);
    for (const sx of [-1, 1]) {
      rbox(group, 0.016, h * 0.3, 0.022, sx * 0.045, splitY + h * 0.24, -d / 2 - 0.014, handleMat, 0.006);
      rbox(group, 0.016, h * 0.18, 0.022, sx * 0.045, splitY * 0.55, -d / 2 - 0.014, handleMat, 0.006);
    }
  } else {
    rbox(group, 0.016, h * 0.26, 0.022, w * 0.38, splitY + h * 0.22, -d / 2 - 0.014, handleMat, 0.006);
    rbox(group, 0.016, h * 0.18, 0.022, w * 0.38, splitY * 0.55, -d / 2 - 0.014, handleMat, 0.006);
  }
}

function buildToilet(group: THREE.Group, w: number, h: number, d: number) {
  const ceramic = mat(0xf7f7f5, 0.22, 0.04);
  const chrome = mat(0xbec4cc, 0.2, 0.8);
  const tankD = d * 0.3;

  // 陶瓷水箱（+Z 靠墙）+ 顶按冲水键
  rbox(group, w * 0.92, h, tankD, 0, h / 2, d / 2 - tankD / 2, ceramic, 0.03);
  cyl(group, 0.022, 0.022, 0.01, 0, h + 0.005, d / 2 - tankD / 2, chrome, 14);

  // 旋转体马桶底座与坐圈
  const bowlH = h * 0.52;
  const bowlR = Math.min(w * 0.46, d * 0.34);
  lathe(
    group,
    [
      [0, 0],
      [bowlR * 0.62, 0],
      [bowlR * 0.72, bowlH * 0.45],
      [bowlR, bowlH * 0.92],
      [bowlR * 0.96, bowlH],
    ],
    0,
    0,
    -d * 0.14,
    ceramic,
    20,
  );
  cyl(group, bowlR * 0.98, bowlR * 0.98, 0.028, 0, bowlH + 0.014, -d * 0.14, mat(0xffffff, 0.18, 0.02), 20);
}

function buildVanity(group: THREE.Group, w: number, h: number, d: number, doubleBasin: boolean) {
  const cabMat = mat(0xebe7e0, 0.68, 0.02);
  const topMat = mat(0xf9f9f7, 0.28, 0.04);
  const basinMat = mat(0xdedcd7, 0.3, 0.05);
  const chrome = mat(0xa8b0b8, 0.22, 0.75);
  const legH = 0.14;
  const bodyH = h - legH - 0.05;

  rbox(group, w, bodyH, d, 0, legH + bodyH / 2, 0, cabMat, 0.014);
  rbox(group, w + 0.015, 0.05, d + 0.015, 0, h - 0.025, 0, topMat, 0.01);
  addDoorSeamAndHandles(group, w * 0.94, bodyH * 0.82, d, legH + bodyH * 0.09, doubleBasin ? 4 : 2);

  const offsets = doubleBasin ? [-w * 0.24, w * 0.24] : [0];
  const basinW = doubleBasin ? w * 0.36 : w * 0.58;
  for (const bx of offsets) {
    rbox(group, basinW, 0.024, d * 0.56, bx, h + 0.008, -d * 0.04, basinMat, 0.014);
    tube(
      group,
      [
        [bx, h, d * 0.34],
        [bx, h + 0.12, d * 0.34],
        [bx, h + 0.15, d * 0.22],
      ],
      0.011,
      chrome,
      10,
    );
  }
}

function buildShower(group: THREE.Group, w: number, h: number, d: number) {
  const tray = mat(0xd8d7d2, 0.58, 0.02);
  const glass = glassMat(0xcbe2ee, 0.24);
  const frame = mat(0x6d737a, 0.36, 0.5);
  const chrome = mat(0xbcc2ca, 0.22, 0.78);
  const glassH = Math.min(2.05, Math.max(1.75, h));

  rbox(group, w, 0.048, d, 0, 0.024, 0, tray, 0.012);
  rbox(group, w, glassH, 0.014, 0, glassH / 2 + 0.04, -d / 2 + 0.014, glass, 0.004, 1);
  rbox(group, 0.014, glassH, d, w / 2 - 0.014, glassH / 2 + 0.04, 0, glass, 0.004, 1);
  rbox(group, w, 0.026, 0.028, 0, glassH + 0.04, -d / 2 + 0.014, frame, 0.005, 1);
  rbox(group, 0.028, 0.026, d, w / 2 - 0.014, glassH + 0.04, 0, frame, 0.005, 1);
  // 花洒立杆与顶喷
  cyl(group, 0.012, 0.012, glassH * 0.72, 0, glassH * 0.56, d / 2 - 0.08, chrome, 10);
  cyl(group, 0.1, 0.09, 0.018, 0, glassH * 0.9, d / 2 - 0.24, chrome, 16);
}

function buildBathtub(group: THREE.Group, w: number, h: number, d: number) {
  const acrylic = mat(0xf7f7f5, 0.22, 0.04);
  const waterMat = glassMat(0xbbe0ef, 0.35);
  const chrome = mat(0xb8c0c8, 0.22, 0.78);
  const wallT = 0.075;

  // 浴缸四壁 + 缸底 + 清水面
  rbox(group, w, 0.1, d, 0, 0.05, 0, acrylic, 0.03);
  rbox(group, w, h, wallT, 0, h / 2, -d / 2 + wallT / 2, acrylic, 0.03);
  rbox(group, w, h, wallT, 0, h / 2, d / 2 - wallT / 2, acrylic, 0.03);
  rbox(group, wallT, h, d, -w / 2 + wallT / 2, h / 2, 0, acrylic, 0.03);
  rbox(group, wallT, h, d, w / 2 - wallT / 2, h / 2, 0, acrylic, 0.03);
  rbox(group, w - wallT * 2.1, 0.02, d - wallT * 2.1, 0, h * 0.68, 0, waterMat, 0.006, 1);

  // 落地弯曲浴缸龙头
  tube(
    group,
    [
      [w / 2 - 0.1, h - 0.02, 0],
      [w / 2 - 0.1, h + 0.16, 0],
      [w / 2 - 0.22, h + 0.18, 0],
    ],
    0.014,
    chrome,
    12,
  );
}

function buildWasherOrDryer(group: THREE.Group, w: number, h: number, d: number, isDryer: boolean) {
  const bodyMat = mat(isDryer ? 0xe1e5ea : 0xedf0f2, 0.35, 0.12);
  const panelMat = mat(0x2a2e34, 0.28, 0.2);
  const drumRing = mat(isDryer ? 0x3b4048 : 0x9aa2ab, 0.28, 0.55);

  rbox(group, w, h, d, 0, h / 2, 0, bodyMat, 0.022);
  // 顶部控制面板 + 旋钮
  rbox(group, w * 0.92, h * 0.15, 0.018, 0, h * 0.88, -d / 2 - 0.006, panelMat, 0.006);
  cyl(group, 0.028, 0.028, 0.02, 0, h * 0.88, -d / 2 - 0.016, drumRing, 14);
  // 前置滚筒玻璃门
  const drumR = Math.min(w, h) * 0.29;
  const ringMesh = new THREE.Mesh(new THREE.TorusGeometry(drumR, 0.022, 10, 24), drumRing);
  ringMesh.position.set(0, h * 0.44, -d / 2 - 0.01);
  group.add(ringMesh);
  const doorGlass = new THREE.Mesh(
    new THREE.CylinderGeometry(drumR * 0.9, drumR * 0.9, 0.024, 24),
    mat(0x22262c, 0.14, 0.25),
  );
  doorGlass.rotation.x = Math.PI / 2;
  doorGlass.position.set(0, h * 0.44, -d / 2 - 0.004);
  group.add(doorGlass);
}

function buildWaterHeater(group: THREE.Group, w: number, h: number, d: number) {
  const tankMat = mat(0xf4f5f7, 0.3, 0.15);
  const capMat = mat(0xd8dde2, 0.38, 0.25);
  const r = Math.min(h, d) * 0.42;
  const tankY = Math.max(r + 0.08, h * 0.62);

  // 横置圆筒储水式电热水器
  const tank = new THREE.Mesh(new THREE.CylinderGeometry(r, r, w * 0.86, 22), tankMat);
  tank.rotation.z = Math.PI / 2;
  tank.position.set(0, tankY, 0);
  group.add(tank);
  for (const sx of [-1, 1]) {
    sphere(group, r * 0.98, sx * w * 0.43, tankY, 0, capMat, 0.45, 1, 1);
  }
  // 温度显示屏 + 冷热水管
  rbox(group, 0.14, 0.08, 0.016, 0, tankY, -r - 0.004, mat(0x23272d, 0.25, 0.15), 0.006);
  for (const sx of [-0.08, 0.08]) {
    cyl(group, 0.012, 0.012, Math.max(0.12, tankY - r), sx, (tankY - r) / 2, 0, mat(0xa8b0b8, 0.3, 0.7), 10);
  }
}

function buildWallTv(group: THREE.Group, w: number, h: number, d: number) {
  const frameMat = mat(0x1f2326, 0.35, 0.25);
  const screenMat = mat(0x0b0e12, 0.16, 0.12);
  const border = Math.min(0.018, w * 0.02, h * 0.02);

  rbox(group, w, h, Math.max(0.028, d * 0.72), 0, h / 2, d * 0.08, frameMat, 0.008, 2);
  rbox(group, w - border * 2, h - border * 2, 0.01, 0, h / 2, -d * 0.32, screenMat, 0.004, 1);
}

function buildFloorAc(group: THREE.Group, w: number, h: number, d: number) {
  const bodyMat = mat(0xf2f3f5, 0.32, 0.1);
  const ventMat = mat(0x2a2f36, 0.4, 0.2);
  const r = Math.min(w, d) * 0.46;

  // 圆柱立式空调机身 + 底部底座 + 竖向出风口
  cyl(group, r * 0.96, r, h - 0.05, 0, (h - 0.05) / 2 + 0.04, 0, bodyMat, 24);
  cyl(group, r * 1.05, r * 1.08, 0.04, 0, 0.02, 0, mat(0xd5dae0, 0.4, 0.2), 24);
  rbox(group, r * 0.56, h * 0.46, 0.02, 0, h * 0.64, -r * 0.94, ventMat, 0.008);
  cyl(group, 0.045, 0.045, 0.012, 0, h * 0.32, -r * 0.96, mat(0x1f2328, 0.2, 0.2), 16);
}

function buildWallAc(group: THREE.Group, w: number, h: number, d: number) {
  const bodyMat = mat(0xf5f6f8, 0.3, 0.08);
  const louverMat = mat(0x4a5058, 0.45, 0.2);
  rbox(group, w, h, d, 0, h / 2, 0, bodyMat, 0.028);
  rbox(group, w * 0.88, h * 0.22, 0.02, 0, h * 0.22, -d / 2 - 0.004, louverMat, 0.006);
}

function buildDishwasher(group: THREE.Group, w: number, h: number, d: number) {
  const steel = mat(0xd6dce2, 0.3, 0.42);
  const panel = mat(0x2c3037, 0.28, 0.25);
  rbox(group, w, h, d, 0, h / 2, 0, steel, 0.016);
  rbox(group, w * 0.94, h * 0.14, 0.018, 0, h * 0.9, -d / 2 - 0.006, panel, 0.005);
  rbox(group, w * 0.62, 0.018, 0.024, 0, h * 0.78, -d / 2 - 0.014, mat(0x8e96a0, 0.25, 0.7), 0.006);
}

function buildOvenTower(group: THREE.Group, w: number, h: number, d: number) {
  const cabMat = mat(0xdfd8cd, 0.72, 0.02);
  const ovenGlass = mat(0x1d2025, 0.16, 0.25);
  const handleMat = mat(0x9ca3ac, 0.26, 0.7);

  rbox(group, w, h, d, 0, h / 2, 0, cabMat, 0.014);
  // 中部双层嵌入式蒸箱 + 烤箱玻璃门
  const unitH = Math.min(0.46, h * 0.22);
  for (const uy of [h * 0.44, h * 0.68]) {
    rbox(group, w * 0.88, unitH, 0.026, 0, uy, -d / 2 - 0.008, ovenGlass, 0.008);
    rbox(group, w * 0.72, 0.016, 0.024, 0, uy + unitH * 0.34, -d / 2 - 0.024, handleMat, 0.005);
  }
}

function buildAirPurifier(group: THREE.Group, w: number, h: number, d: number) {
  const bodyMat = mat(0xf4f5f7, 0.36, 0.06);
  const grillMat = mat(0x3a3f47, 0.5, 0.2);

  rbox(group, w, h, d, 0, h / 2, 0, bodyMat, 0.036);
  // 顶部出风格栅 + 指示屏
  rbox(group, w * 0.78, 0.016, d * 0.78, 0, h + 0.004, 0, grillMat, 0.006);
  cyl(group, Math.min(w, d) * 0.18, Math.min(w, d) * 0.18, 0.012, 0, h * 0.68, -d / 2 - 0.004, mat(0x20242a, 0.2, 0.2), 16);
}

function buildPiano(group: THREE.Group, w: number, h: number, d: number) {
  const lacquer = mat(0x1b1d21, 0.18, 0.18);
  const whiteKey = mat(0xfaf8f3, 0.3, 0.02);
  const blackKey = mat(0x141518, 0.35, 0.05);
  const brass = mat(0xd1b164, 0.28, 0.78);

  // 主琴身（背侧 +Z）
  const backD = d * 0.56;
  rbox(group, w, h, backD, 0, h / 2, d / 2 - backD / 2, lacquer, 0.016);
  // 琴键台（向 -Z 伸出）
  const keyY = Math.min(0.74, h * 0.62);
  rbox(group, w * 0.96, 0.11, d * 0.48, 0, keyY, -d * 0.22, lacquer, 0.012);
  // 两侧琴腿
  for (const sx of [-1, 1]) {
    rbox(group, 0.065, keyY, 0.075, sx * (w * 0.44), keyY / 2, -d * 0.36, lacquer, 0.01);
  }
  // 白键与黑键
  rbox(group, w * 0.86, 0.022, d * 0.26, 0, keyY + 0.062, -d * 0.26, whiteKey, 0.004, 1);
  const blackCount = 12;
  for (let i = 0; i < blackCount; i += 1) {
    if (i % 7 === 2 || i % 7 === 6) continue;
    const bx = -w * 0.38 + (w * 0.76 * i) / (blackCount - 1);
    rbox(group, 0.024, 0.018, d * 0.14, bx, keyY + 0.078, -d * 0.2, blackKey, 0.003, 1);
  }
  // 三枚黄铜踏板
  for (const px of [-0.08, 0, 0.08]) {
    rbox(group, 0.026, 0.014, 0.07, px, 0.05, -d * 0.06, brass, 0.004, 1);
  }
}

function buildTreadmill(group: THREE.Group, w: number, h: number, d: number) {
  const frame = mat(0x2f343c, 0.42, 0.45);
  const belt = mat(0x1f2227, 0.85, 0.05);
  const accent = mat(0x9ca4ae, 0.35, 0.5);

  // 跑台底座 + 跑带
  rbox(group, w, 0.13, d, 0, 0.065, 0, frame, 0.02);
  rbox(group, w * 0.78, 0.02, d * 0.82, 0, 0.136, -d * 0.04, belt, 0.005, 1);
  // 前端电机盖（+Z 端）
  rbox(group, w * 0.96, 0.18, d * 0.18, 0, 0.14, d / 2 - d * 0.1, accent, 0.024);

  // 两侧倾斜立柱与扶手
  const topY = Math.max(1.05, h * 0.86);
  for (const sx of [-1, 1]) {
    const x = sx * (w / 2 - 0.05);
    rod(group, [x, 0.13, d * 0.38], [x, topY, d * 0.24], 0.024, frame, 10);
    rod(group, [x, topY * 0.88, d * 0.24], [x, topY * 0.82, -d * 0.08], 0.02, frame, 10);
  }
  // 仪表控制台
  const consoleMesh = rbox(group, w * 0.88, 0.18, 0.26, 0, topY, d * 0.24, frame, 0.02);
  consoleMesh.rotation.x = 0.45;
  const screen = rbox(group, w * 0.56, 0.016, 0.14, 0, topY + 0.09, d * 0.24, mat(0x1c2838, 0.2, 0.15), 0.004, 1);
  screen.rotation.x = 0.45;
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

function tagFurnitureGroup(group: THREE.Group, furnitureId: string, isOutside: boolean) {
  group.traverse((child: THREE.Object3D) => {
    child.userData.furnitureId = furnitureId;
    if (child instanceof THREE.Mesh) {
      child.castShadow = true;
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

/**
 * 构建程序化 3D 家具模型（覆盖 floorplan-3d 全部 60 款家具及项目全部既有品类，彻底移除通用方块兜底）。
 */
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

  switch (key) {
    // 卧室 (12)
    case "bed-180":
    case "bed-150":
      buildBed(group, w, h, d, false, item.color);
      break;
    case "bed-single":
      buildBed(group, w, h, d, true, item.color);
      break;
    case "crib":
      buildCrib(group, w, h, d);
      break;
    case "nightstand":
      buildNightstand(group, w, h, d);
      break;
    case "wardrobe":
    case "wardrobe-small":
      buildWardrobe(group, w, h, d);
      break;
    case "dresser":
      buildDresser(group, w, h, d);
      break;
    case "desk":
    case "long-desk":
      buildDesk(group, w, h, d);
      break;
    case "chair":
    case "dining-chair":
      buildChair(group, w, h, d, "dining");
      break;
    case "bookshelf":
    case "bookshelf-large":
      buildBookshelf(group, w, h, d);
      break;
    case "bay-cushion":
      buildBayCushion(group, w, h, d, item.color);
      break;

    // 客厅 (14)
    case "sofa-3":
      buildSofa(group, w, h, d, "3", item.color);
      break;
    case "sofa-2":
      buildSofa(group, w, h, d, "2", item.color);
      break;
    case "sofa-corner":
      buildSofa(group, w, h, d, "corner", item.color);
      break;
    case "sofa-1":
      buildSofa(group, w, h, d, "1", item.color);
      break;
    case "beanbag":
      buildBeanbag(group, w, h, d, item.color);
      break;
    case "coffee-table":
      buildCoffeeTable(group, w, h, d);
      break;
    case "side-table":
      buildSideTable(group, w, h, d);
      break;
    case "tv-cabinet":
      buildTvCabinet(group, w, h, d);
      break;
    case "rug":
      buildRug(group, w, h, d, options?.rugWeave ?? null);
      break;
    case "shoe-cabinet":
      buildCabinet(group, w, h, d, item.color || 0xd5c7b4, false);
      break;
    case "entry-cabinet":
      buildCabinet(group, w, h, d, item.color || 0xd2c3ae, true);
      break;
    case "floor-lamp":
      buildFloorLamp(group, w, h, d);
      break;
    case "plant":
      buildPlant(group, w, h, d, false);
      break;
    case "plant-large":
      buildPlant(group, w, h, d, true);
      break;

    // 餐厨 (11)
    case "dining-table":
    case "dining-table-6":
      buildDiningTable(group, w, h, d, false, false);
      break;
    case "round-table":
      buildDiningTable(group, w, h, d, true, false);
      break;
    case "dining-set":
      buildDiningTable(group, w, h, d, false, true);
      break;
    case "kitchen-island":
      buildKitchenCounter(group, w, h, d, "island");
      break;
    case "bar-stool":
      buildChair(group, w, h, d, "bar");
      break;
    case "kitchen-counter":
      buildKitchenCounter(group, w, h, d, "counter");
      break;
    case "gas-stove":
      buildKitchenCounter(group, w, h, d, "stove");
      break;
    case "sink":
      buildKitchenCounter(group, w, h, d, "sink");
      break;
    case "fridge":
      buildFridge(group, w, h, d, false);
      break;
    case "sideboard":
      buildCabinet(group, w, h, d, item.color || 0xcbb497, true);
      break;

    // 卫浴 (8)
    case "toilet":
      buildToilet(group, w, h, d);
      break;
    case "vanity":
      buildVanity(group, w, h, d, false);
      break;
    case "vanity-double":
      buildVanity(group, w, h, d, true);
      break;
    case "shower":
      buildShower(group, w, h, d);
      break;
    case "bathtub":
      buildBathtub(group, w, h, d);
      break;
    case "washer":
      buildWasherOrDryer(group, w, h, d, false);
      break;
    case "water-heater":
      buildWaterHeater(group, w, h, d);
      break;
    case "storage-cabinet":
      buildCabinet(group, w, h, d, item.color || 0xd8cfc2, false);
      break;

    // 家电 (9)
    case "tv-65":
    case "tv-55":
      buildWallTv(group, w, h, d);
      break;
    case "fridge-french":
      buildFridge(group, w, h, d, true);
      break;
    case "floor-ac":
      buildFloorAc(group, w, h, d);
      break;
    case "wall-ac":
      buildWallAc(group, w, h, d);
      break;
    case "dishwasher":
      buildDishwasher(group, w, h, d);
      break;
    case "oven-tower":
      buildOvenTower(group, w, h, d);
      break;
    case "dryer":
      buildWasherOrDryer(group, w, h, d, true);
      break;
    case "air-purifier":
      buildAirPurifier(group, w, h, d);
      break;

    // 书房 · 休闲 (6)
    case "office-chair":
      buildChair(group, w, h, d, "office");
      break;
    case "piano":
      buildPiano(group, w, h, d);
      break;
    case "treadmill":
      buildTreadmill(group, w, h, d);
      break;
    case "reading-chair":
      buildReadingChair(group, w, h, d, item.color);
      break;

    // 项目既有扩展品类
    case "curtain":
      buildCurtain(group, w, h, d, item.curtainStyle);
      break;
    case "coat-rack":
      buildCoatRack(group, w, h, d);
      break;
    case "soft-decor":
      buildSoftDecor(group, w, h, d, item.color);
      break;
    case "wall-art":
    case "wall-mirror":
    case "wall-shelf":
    case "wall-lamp":
      buildWallDecor(group, w, h, d, key, item.color);
      break;
  }

  tagFurnitureGroup(group, item.id, item.isOutside);
  return group;
}
