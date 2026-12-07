import {
  catalogData,
  furnitureSvgNodes,
  presets,
  type FurnitureSvgNode,
} from "@tonycc/plan-editor";

export const FURNITURE_GROUPS = [
  "全部",
  "客厅",
  "卧室",
  "餐厅",
  "厨房",
  "卫浴",
  "书房",
  "玄关阳台",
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
  // 卧室
  bed: "卧室",
  wardrobe: "卧室",
  nightstand: "卧室",
  dresser: "卧室",
  "kids-bed": "卧室",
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
  // 卫浴
  toilet: "卫浴",
  washbasin: "卫浴",
  shower: "卫浴",
  vanity: "卫浴",
  // 玄关阳台
  "washing-machine": "玄关阳台",
  "shoe-cabinet": "玄关阳台",
  "storage-cabinet": "玄关阳台",
  "coat-rack": "玄关阳台",
};

const GROUP_ORDER = new Map<string, number>(
  FURNITURE_GROUPS.map((group, index) => [group, index]),
);

export interface FurnitureCatalogEntry {
  id: string;
  label: string;
  group: FurnitureGroup;
  defaultWidth: number;
  defaultDepth: number;
  defaultHeight: number;
  presetId: string;
  ink: string;
  shapes: FurnitureSvgNode[];
  viewBox: string;
}

export function buildFurnitureCatalog(): FurnitureCatalogEntry[] {
  const categories = catalogData.categories as Record<
    string,
    { label: string; sizes: readonly (readonly number[])[]; symbol: string }
  >;
  const entries: FurnitureCatalogEntry[] = [];

  for (const [id, category] of Object.entries(categories)) {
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
      label: category.label,
      group: CATEGORY_GROUP_MAP[id] ?? "其他",
      defaultWidth,
      defaultDepth,
      defaultHeight,
      presetId,
      ink: symbol.ink,
      shapes: symbol.nodes,
      viewBox: `${-pad} ${-pad} ${defaultWidth + pad * 2} ${defaultDepth + pad * 2}`,
    });
  }

  return entries.sort((a, b) => {
    const ga = GROUP_ORDER.get(a.group) ?? 99;
    const gb = GROUP_ORDER.get(b.group) ?? 99;
    return ga - gb;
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
