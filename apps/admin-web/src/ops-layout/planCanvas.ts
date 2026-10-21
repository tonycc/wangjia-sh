import { furnitureSvgNodes, type FurnitureSvgNode } from "@tonycc/plan-editor";
import type { components } from "../../../../packages/api-client/src/generated/schema";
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
  ink: string;
  shapes: FurnitureSvgNode[];
}

export interface PlanCanvasModel extends StructureCanvasModel {
  furniture: PlanFurnitureSymbol[];
}

export function planCanvas(document: PlanDocument): PlanCanvasModel {
  const structure = structureCanvas(document);
  const furniture = Object.entries(document.furniture).map(([id, item]) => {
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
      ink: symbol.ink,
      shapes: symbol.nodes,
    };
  });
  return { ...structure, furniture };
}
