export interface RoomNameOption {
  label: string;
  type: string;
}

/** 可选空间名称；选中后同步写入用途 type。 */
export const ROOM_NAME_OPTIONS: RoomNameOption[] = [
  { label: "主卧", type: "bedroom" },
  { label: "次卧", type: "bedroom" },
  { label: "卧室", type: "bedroom" },
  { label: "儿童房", type: "bedroom" },
  { label: "客餐厅", type: "living_dining" },
  { label: "客厅", type: "living" },
  { label: "餐厅", type: "dining" },
  { label: "厨房", type: "kitchen" },
  { label: "卫生间", type: "bathroom" },
  { label: "书房", type: "study" },
  { label: "阳台", type: "balcony" },
  { label: "入户花园", type: "balcony" },
  { label: "玄关", type: "hallway" },
  { label: "过道", type: "hallway" },
  { label: "待确认", type: "unknown" },
];

export function buildRoomNameOptions(
  currentName?: string,
  currentType = "unknown",
): RoomNameOption[] {
  const trimmed = (currentName ?? "").trim();
  if (trimmed && !ROOM_NAME_OPTIONS.some((item) => item.label === trimmed)) {
    return [{ label: trimmed, type: currentType || "unknown" }, ...ROOM_NAME_OPTIONS];
  }
  return ROOM_NAME_OPTIONS;
}

export function resolveRoomTypeForName(name: string, fallbackType = "unknown"): string {
  const trimmed = name.trim();
  const matched = ROOM_NAME_OPTIONS.find((item) => item.label === trimmed);
  return matched ? matched.type : fallbackType || "unknown";
}
