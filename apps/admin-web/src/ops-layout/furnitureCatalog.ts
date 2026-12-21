import {
  catalogData,
  furnitureStyles,
  furnitureSvgNodes,
  isWallMounted,
  presets,
  stylePresetId,
  type FurnitureStyle,
  type FurnitureSvgNode,
} from "@tonycc/plan-editor";
import type {
  PlanFurnitureCatalogItem,
  PlanFurnitureResizeMode,
} from "../api/planFurniture";

export const FURNITURE_GROUPS = [
  "全部",
  "客厅",
  "卧室",
  "餐厅",
  "厨房",
  "卫浴",
  "书房",
  "玄关阳台",
  "墙面装饰",
] as const;

export type FurnitureGroup = (typeof FURNITURE_GROUPS)[number] | "其他";

const CATEGORY_GROUP_MAP: Record<string, FurnitureGroup> = {
  // 客厅
  sofa: "客厅",
  "coffee-table": "客厅",
  "tv-cabinet": "客厅",
  "lounge-chair": "客厅",
  "side-table": "客厅",
  rug: "客厅",
  curtain: "客厅",
  "soft-decor": "客厅",
  "floor-lamp": "客厅",
  plant: "客厅",
  "floor-air-conditioner": "客厅",
  "air-purifier": "客厅",
  piano: "客厅",
  // 卧室
  bed: "卧室",
  wardrobe: "卧室",
  nightstand: "卧室",
  dresser: "卧室",
  "kids-bed": "卧室",
  "bay-cushion": "卧室",
  // 餐厅
  "dining-set": "餐厅",
  "dining-table": "餐厅",
  chair: "餐厅",
  sideboard: "餐厅",
  // 书房
  desk: "书房",
  bookshelf: "书房",
  // 厨房
  sink: "厨房",
  stove: "厨房",
  "kitchen-cabinet": "厨房",
  refrigerator: "厨房",
  "kitchen-island": "厨房",
  dishwasher: "厨房",
  // 卫浴
  toilet: "卫浴",
  washbasin: "卫浴",
  shower: "卫浴",
  vanity: "卫浴",
  bathtub: "卫浴",
  "water-heater": "卫浴",
  // 玄关阳台
  "washing-machine": "玄关阳台",
  "shoe-cabinet": "玄关阳台",
  "storage-cabinet": "玄关阳台",
  "coat-rack": "玄关阳台",
  treadmill: "玄关阳台",
  // 墙面装饰
  "wall-art": "墙面装饰",
  "wall-mirror": "墙面装饰",
  "wall-tv": "墙面装饰",
  "wall-shelf": "墙面装饰",
  "wall-lamp": "墙面装饰",
  "wall-air-conditioner": "墙面装饰",
};

const GROUP_ORDER = new Map<string, number>(
  FURNITURE_GROUPS.map((group, index) => [group, index]),
);

export interface FurnitureCatalogEntry {
  id: string;
  semanticCategory: string;
  label: string;
  group: FurnitureGroup;
  defaultWidth: number;
  defaultDepth: number;
  defaultHeight: number;
  presetId: string;
  ink: string;
  shapes: FurnitureSvgNode[];
  viewBox: string;
  resizeMode: PlanFurnitureResizeMode;
  imageUrl?: string;
  isCustom?: boolean;
  linkedAssetCode?: string | null;
  linkedAssetName?: string | null;
  modelGlbUrl?: string;
}

function remoteItemToEntry(item: PlanFurnitureCatalogItem): FurnitureCatalogEntry {
  const isBuiltin = item.source_kind === "builtin";
  const pad = Math.round(Math.max(item.width_mm, item.depth_mm) * 0.14);
  const group = (FURNITURE_GROUPS as readonly string[]).includes(item.space_group)
    ? (item.space_group as FurnitureGroup)
    : CATEGORY_GROUP_MAP[item.semantic_category] ?? "其他";
  const imageUrl = item.image_url || undefined;
  const symbol = !imageUrl
    ? furnitureSvgNodes({
      categoryId: item.semantic_category,
      width: item.width_mm,
      depth: item.depth_mm,
      presetId: item.preset_id,
    })
    : { ink: "#3a3f3c", nodes: [] as FurnitureSvgNode[] };

  return {
    id: isBuiltin ? item.semantic_category : item.preset_id,
    semanticCategory: item.semantic_category,
    label: item.name,
    group,
    defaultWidth: item.width_mm,
    defaultDepth: item.depth_mm,
    defaultHeight: item.height_mm,
    presetId: item.preset_id,
    ink: symbol.ink,
    shapes: symbol.nodes,
    viewBox: `${-pad} ${-pad} ${item.width_mm + pad * 2} ${item.depth_mm + pad * 2}`,
    resizeMode: isWallMounted({ categoryId: item.semantic_category }) ? "free" : item.resize_mode,
    imageUrl,
    isCustom: !isBuiltin,
    linkedAssetCode: item.linked_asset_code ?? null,
    linkedAssetName: item.linked_asset_name ?? null,
    modelGlbUrl: item.model_glb_url || undefined,
  };
}

function styleToEntry(style: FurnitureStyle): FurnitureCatalogEntry {
  const presetId = stylePresetId(style.key);
  const symbol = furnitureSvgNodes({ categoryId: style.categoryId, width: style.width, depth: style.depth, presetId });
  const pad = Math.round(Math.max(style.width, style.depth) * 0.14);
  return {
    id: presetId,
    semanticCategory: style.categoryId,
    label: style.label,
    group: (FURNITURE_GROUPS as readonly string[]).includes(style.group)
      ? (style.group as FurnitureGroup)
      : CATEGORY_GROUP_MAP[style.categoryId] ?? "其他",
    defaultWidth: style.width,
    defaultDepth: style.depth,
    defaultHeight: style.height,
    presetId,
    ink: symbol.ink,
    shapes: symbol.nodes,
    viewBox: `${-pad} ${-pad} ${style.width + pad * 2} ${style.depth + pad * 2}`,
    resizeMode: isWallMounted({ categoryId: style.categoryId }) ? "free" : "proportional",
    isCustom: false,
  };
}

/** 款式紧跟所属品类的内置条目；品类不在目录中（如内置项已下线）时不列出它的款式。 */
function withStyles(entries: FurnitureCatalogEntry[]): FurnitureCatalogEntry[] {
  const result = [...entries];
  for (const style of furnitureStyles) {
    let at = -1;
    result.forEach((entry, index) => {
      if (!entry.isCustom && entry.semanticCategory === style.categoryId) at = index;
    });
    if (at >= 0) result.splice(at + 1, 0, styleToEntry(style));
  }
  return result;
}

export function buildFurnitureCatalog(
  publishedItems: readonly PlanFurnitureCatalogItem[] = [],
  options?: { useRemoteAsSource?: boolean },
): FurnitureCatalogEntry[] {
  const hasBuiltinInRemote = publishedItems.some((item) => item.source_kind === "builtin");
  const useRemoteOnly = options?.useRemoteAsSource ?? hasBuiltinInRemote;

  const entries: FurnitureCatalogEntry[] = publishedItems.map(remoteItemToEntry);

  if (!useRemoteOnly) {
    const categories = catalogData.categories as Record<
      string,
      { label: string; sizes: readonly (readonly number[])[]; symbol: string }
    >;
    for (const [id, category] of Object.entries(categories)) {
      if (id === "soft-decor") continue;
      const firstSize = category.sizes[0];
      if (!firstSize || firstSize.length < 2) continue;
      const defaultWidth = firstSize[0];
      const defaultDepth = firstSize[1];
      const defaultHeight = firstSize[2] ?? 800;
      const presetId = presets(id)[0]?.id ?? `${id}-1`;
      const symbol = furnitureSvgNodes({
        categoryId: id,
        width: defaultWidth,
        depth: defaultDepth,
        presetId,
      });
      const pad = Math.round(Math.max(defaultWidth, defaultDepth) * 0.14);
      entries.push({
        id,
        semanticCategory: id,
        label: category.label,
        group: CATEGORY_GROUP_MAP[id] ?? "其他",
        defaultWidth,
        defaultDepth,
        defaultHeight,
        presetId,
        ink: symbol.ink,
        shapes: symbol.nodes,
        viewBox: `${-pad} ${-pad} ${defaultWidth + pad * 2} ${defaultDepth + pad * 2}`,
        resizeMode: isWallMounted({ categoryId: id }) ? "free" : "proportional",
        isCustom: false,
      });
    }
  }

  return withStyles(entries).sort((a, b) => {
    const ga = GROUP_ORDER.get(a.group) ?? 99;
    const gb = GROUP_ORDER.get(b.group) ?? 99;
    if (ga !== gb) return ga - gb;
    if (Boolean(a.isCustom) !== Boolean(b.isCustom)) return a.isCustom ? -1 : 1;
    return 0;
  });
}

export function filterFurnitureCatalog(
  entries: readonly FurnitureCatalogEntry[],
  group: FurnitureGroup,
  keyword: string,
): FurnitureCatalogEntry[] {
  const needle = keyword.trim().toLowerCase();
  return entries.filter((entry) => {
    if (group !== "全部" && entry.group !== group) return false;
    if (!needle) return true;
    return (
      entry.label.toLowerCase().includes(needle)
      || entry.id.toLowerCase().includes(needle)
      || entry.group.toLowerCase().includes(needle)
    );
  });
}
