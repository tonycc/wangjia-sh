import { furnitureSvgNodes, isRug, isWallMounted, type FurnitureSvgNode } from "@tonycc/plan-editor";
import type { components } from "../../../../packages/api-client/src/generated/schema";
import type {
  PlanFurniture3DAssetCatalogItem,
  PlanFurnitureCatalogItem,
  PlanFurnitureResizeMode,
} from "../api/planFurniture";
import {
  structureCanvas,
  type StructureCanvasModel,
  type StructureCanvasOptions,
} from "./structureCanvas";

type PlanDocument = components["schemas"]["PlanDocument"];

export interface PlanFurnitureSymbol {
  id: string;
  x: number;
  y: number;
  rotation: number;
  width: number;
  depth: number;
  categoryId: string;
  presetId: string;
  ink: string;
  shapes: FurnitureSvgNode[];
  imageUrl?: string;
  resizeMode: PlanFurnitureResizeMode;
  customName?: string;
}

export interface PlanCanvasModel extends StructureCanvasModel {
  furniture: PlanFurnitureSymbol[];
}

export function planCanvas(
  document: PlanDocument,
  customByPresetId?: ReadonlyMap<string, PlanFurnitureCatalogItem>,
  builtinByCategory?: ReadonlyMap<string, PlanFurnitureCatalogItem>,
  options?: StructureCanvasOptions,
  assets3dById?: ReadonlyMap<string, PlanFurniture3DAssetCatalogItem>,
): PlanCanvasModel {
  const structure = structureCanvas(document, options);
  const furniture = Object.entries(document.furniture).map(([id, item]) => {
    const matchedAsset3D = item.presetId.startsWith("asset:")
      ? assets3dById?.get(item.presetId.slice("asset:".length))
      : undefined;
    const matched =
      customByPresetId?.get(item.presetId) ??
      (!item.presetId.startsWith("custom:") && !item.presetId.startsWith("asset:")
        ? builtinByCategory?.get(item.categoryId)
        : undefined);
    const symbol = furnitureSvgNodes({
      categoryId: item.categoryId,
      width: item.width,
      depth: item.depth,
      presetId: item.presetId,
    });
    return {
      id,
      x: item.x,
      y: item.y,
      rotation: item.rotation,
      width: item.width,
      depth: item.depth,
      categoryId: item.categoryId,
      presetId: item.presetId,
      ink: symbol.ink,
      shapes: symbol.nodes,
      imageUrl: matched?.image_url || undefined,
      // 墙饰只改宽度，图片须随实际宽度拉伸。
      resizeMode: isWallMounted(item) ? "free" : matched?.resize_mode ?? "proportional",
      customName: matchedAsset3D?.name ?? matched?.name,
    };
  });
  // 地毯垫在最底层，避免盖住茶几；墙饰画在最上层，避免被靠墙的柜子、沙发盖住而无法点选。
  const layer = (item: PlanFurnitureSymbol) => (isRug(item) ? -1 : Number(isWallMounted(item)));
  furniture.sort((a, b) => layer(a) - layer(b));
  return { ...structure, furniture };
}
