import type { DesignAssetSemanticCategory } from "../../api/client";

/** 受控布局词汇的展示文案（与配置页「布局类别」列一致）。 */
export const LAYOUT_CATEGORY_LABELS: Record<string, string> = {
  sofa: "沙发",
  chair: "座椅（椅/凳/单人沙发椅）",
  coffee_table: "茶几",
  table: "桌台（书桌/边几/工作台）",
  tv_stand: "矮柜（电视柜/斗柜/地柜）",
  bed: "床",
  nightstand: "床头几（床头柜/床边几）",
  wardrobe: "高柜（衣柜/到顶柜）",
  dining: "餐桌椅",
  sideboard: "储物柜（餐边柜/鞋柜/斗柜/置物柜）",
  vanity: "浴室柜",
  lighting: "灯具/照明（各类灯）",
  toilet: "马桶/洁具（卫浴洁具）",
};

export function layoutCategoryDisplayLabel(code: string): string {
  return LAYOUT_CATEGORY_LABELS[code] || code;
}

/** 语义类别在表单/筛选中的展示文案：保留类别名称，布局类别作附加说明。 */
export function semanticCategoryDisplayLabel(item: DesignAssetSemanticCategory): string {
  const layoutNote = item.layout_category
    ? layoutCategoryDisplayLabel(item.layout_category)
    : null;
  if (layoutNote && layoutNote !== item.label && item.layout_category !== item.code) {
    return `${item.label} · ${layoutNote}`;
  }
  if (item.aliases.length > 0) {
    return `${item.label}（${item.aliases.join("/")}）`;
  }
  return item.label;
}

export function filterSemanticCategories(
  categories: DesignAssetSemanticCategory[],
  lookup: { keyword?: string; roomTypeCode?: string; zoneTypeCode?: string; selectedCode?: string },
): DesignAssetSemanticCategory[] {
  const needle = (lookup.keyword || "").trim().toLowerCase();
  const filtered = categories.filter((item) => {
    const contexts = item.recommended_contexts ?? [];
    const matchesKeyword = !needle
      || item.code.toLowerCase().includes(needle)
      || item.label.toLowerCase().includes(needle)
      || item.aliases.some((alias) => alias.toLowerCase().includes(needle));
    const matchesContext = !lookup.roomTypeCode && !lookup.zoneTypeCode
      || contexts.some((context) => (
        (!lookup.roomTypeCode || context.room_type_code === lookup.roomTypeCode)
        && (!lookup.zoneTypeCode || context.zone_type_code === lookup.zoneTypeCode)
      ));
    return matchesKeyword && matchesContext;
  });
  const selected = categories.find((item) => item.code === lookup.selectedCode);
  if (selected && !filtered.some((item) => item.code === selected.code)) {
    return [selected, ...filtered];
  }
  return filtered;
}
