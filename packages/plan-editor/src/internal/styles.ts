import { catalog } from "./layout-candidates";
import type { Furniture } from "./model";

/** 目录款式的 presetId 前缀：`style:<key>`。 */
export const STYLE_PRESET_PREFIX = "style:";

export interface FurnitureStyle {
  key: string;
  categoryId: string;
  label: string;
  group: string;
  width: number;
  depth: number;
  height: number;
}

export const furnitureStyles: readonly FurnitureStyle[] = Object.entries(catalog.styles).map(([key, style]) => ({
  key,
  categoryId: style.categoryId,
  label: style.label,
  group: style.group,
  width: style.size[0],
  depth: style.size[1],
  height: style.size[2],
}));

const byKey = new Map(furnitureStyles.map((style) => [style.key, style]));

export const stylePresetId = (key: string): string => `${STYLE_PRESET_PREFIX}${key}`;

/** 家具所选的目录款式；款式不存在或不属于该品类时返回 undefined。 */
export function furnitureStyle(item: Pick<Furniture, "categoryId" | "presetId">): FurnitureStyle | undefined {
  if (!item.presetId.startsWith(STYLE_PRESET_PREFIX)) return undefined;
  const style = byKey.get(item.presetId.slice(STYLE_PRESET_PREFIX.length));
  return style?.categoryId === item.categoryId ? style : undefined;
}
