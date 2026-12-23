/** 酷家乐户型搜索常用筛选项（与运营户型库示例图对齐）。 */

export const ROOM_FILTERS = [
  { label: "不限", value: null },
  { label: "1室", value: 1 },
  { label: "2室", value: 2 },
  { label: "3室", value: 3 },
  { label: "4室", value: 4 },
  { label: "5室及以上", value: 5 },
] as const;

export const AREA_FILTERS = [
  { label: "不限", value: null },
  { label: "60m²以下", value: 1 },
  { label: "60-80m²", value: 2 },
  { label: "80-100m²", value: 3 },
  { label: "100-120m²", value: 4 },
  { label: "120-150m²", value: 5 },
  { label: "150-200m²", value: 6 },
  { label: "200-300m²", value: 7 },
  { label: "300-500m²", value: 8 },
  { label: "500m²以上", value: 9 },
] as const;

export type RoomFilterValue = (typeof ROOM_FILTERS)[number]["value"];
export type AreaFilterValue = (typeof AREA_FILTERS)[number]["value"];
