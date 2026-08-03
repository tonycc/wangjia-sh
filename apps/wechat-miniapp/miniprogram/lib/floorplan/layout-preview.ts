import type { ConfirmRoom, PlanFurniture } from "./plan-view";

export type LayoutDecorStyle = "light-luxury" | "modern-minimal" | "warm-wood";

const MATERIAL_ASSETS = {
  balcony: "/assets/textures/balcony-tile.svg",
  stone: "/assets/textures/stone-light.svg",
  tile: "/assets/textures/tile-light.svg",
  wood: "/assets/textures/wood-floor.jpg",
} as const;

export function toLayoutDecorStyle(styleCode: string): LayoutDecorStyle {
  if (styleCode === "warm_wood") {
    return "warm-wood";
  }
  if (styleCode === "light_luxury") {
    return "light-luxury";
  }
  return "modern-minimal";
}

function roomMaterialSource(room: ConfirmRoom, style: LayoutDecorStyle): string {
  if (room.hueClass === "room-hue-bath" || room.hueClass === "room-hue-kitchen") {
    return MATERIAL_ASSETS.tile;
  }
  if (room.hueClass === "room-hue-balcony") {
    return MATERIAL_ASSETS.balcony;
  }
  if (
    style === "warm-wood" ||
    room.hueClass === "room-hue-bedroom" ||
    room.hueClass === "room-hue-study"
  ) {
    return MATERIAL_ASSETS.wood;
  }
  return MATERIAL_ASSETS.stone;
}

// 彩平图只改变房间的展示材质，不改动结构几何和布局坐标。
export function applyRoomMaterialProfile(
  rooms: readonly ConfirmRoom[],
  style: LayoutDecorStyle,
): ConfirmRoom[] {
  return rooms.map((room) => ({
    ...room,
    materialSrc: roomMaterialSource(room, style),
  }));
}

export type PreviewAssetLoader = (source: string) => Promise<string | null>;

function isRemoteAsset(source: string): boolean {
  return /^https?:\/\//i.test(source);
}

// 同一家具贴图只预加载一次。失败时提前绑定本地 SVG，彩平切换后不会先闪空白再回退。
export async function preloadFurnitureAssetMap(
  furniture: readonly PlanFurniture[],
  loadAsset: PreviewAssetLoader,
): Promise<Map<string, string>> {
  const fallbackBySource = new Map<string, string>();
  for (const item of furniture) {
    if (isRemoteAsset(item.icon) && !fallbackBySource.has(item.icon)) {
      fallbackBySource.set(item.icon, item.fallbackIcon);
    }
  }

  const resolved = new Map<string, string>();
  await Promise.all(
    [...fallbackBySource].map(async ([source, fallback]) => {
      const localPath = await loadAsset(source);
      resolved.set(source, localPath || fallback || source);
    }),
  );
  return resolved;
}

export function applyFurnitureAssetMap(
  furniture: readonly PlanFurniture[],
  resolved: ReadonlyMap<string, string>,
): PlanFurniture[] {
  return furniture.map((item) => ({
    ...item,
    icon: resolved.get(item.icon) || item.icon,
  }));
}
