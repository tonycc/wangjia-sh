import { furnitureSvgNodes, type FurnitureSvgNode } from "@tonycc/plan-editor";
import type { components } from "../../../../packages/api-client/src/generated/schema";
import type { PlanFurnitureCatalogItem, PlanFurnitureResizeMode } from "../api/planFurniture";
import { structureCanvas, type StructureCanvasModel } from "./structureCanvas";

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
): PlanCanvasModel {
  const structure = structureCanvas(document);
  const furniture = Object.entries(document.furniture).map(([id, item]) => {
    const custom = customByPresetId?.get(item.presetId);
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
      imageUrl: custom?.image_url,
      resizeMode: custom?.resize_mode ?? "proportional",
      customName: custom?.name,
    };
  });
  return { ...structure, furniture };
}
