import type { Furniture } from "../internal/model";
import { furnitureShapes, type Shape, type ShapeStyle } from "./furniture-shapes";

const INK = "#3a3f3c";

const SHAPE_STYLES: Record<ShapeStyle, { fill?: string; strokeWidth: number }> = {
  outline: { fill: "#ffffff", strokeWidth: 20 },
  frame: { strokeWidth: 20 },
  "detail-fill": { fill: "#ffffff", strokeWidth: 16 },
  detail: { strokeWidth: 16 },
  wet: { fill: "#dceaf4", strokeWidth: 16 },
};

export type FurnitureSvgNode =
  | {
      kind: "rect";
      key: string;
      x: number;
      y: number;
      width: number;
      height: number;
      rx: number;
      fill: string | "none";
      strokeWidth: number;
    }
  | {
      kind: "line";
      key: string;
      x1: number;
      y1: number;
      x2: number;
      y2: number;
      strokeWidth: number;
    }
  | {
      kind: "circle";
      key: string;
      cx: number;
      cy: number;
      r: number;
      fill: string | "none";
      strokeWidth: number;
    }
  | {
      kind: "ellipse";
      key: string;
      cx: number;
      cy: number;
      rx: number;
      ry: number;
      fill: string | "none";
      strokeWidth: number;
    }
  | {
      kind: "polyline";
      key: string;
      points: string;
      closed: boolean;
      fill: string | "none";
      strokeWidth: number;
    };

function styleOf(style: ShapeStyle) {
  const configured = SHAPE_STYLES[style];
  return {
    fill: configured.fill ?? ("none" as const),
    strokeWidth: configured.strokeWidth,
  };
}

function toNode(shape: Shape, index: number): FurnitureSvgNode {
  const style = styleOf(shape.style);
  const key = `${shape.kind}-${index}`;
  if (shape.kind === "rect") {
    return {
      kind: "rect",
      key,
      x: shape.x,
      y: shape.y,
      width: shape.width,
      height: shape.height,
      rx: shape.radius,
      fill: style.fill,
      strokeWidth: style.strokeWidth,
    };
  }
  if (shape.kind === "line") {
    return {
      kind: "line",
      key,
      x1: shape.x1,
      y1: shape.y1,
      x2: shape.x2,
      y2: shape.y2,
      strokeWidth: style.strokeWidth,
    };
  }
  if (shape.kind === "circle") {
    return {
      kind: "circle",
      key,
      cx: shape.cx,
      cy: shape.cy,
      r: shape.r,
      fill: style.fill,
      strokeWidth: style.strokeWidth,
    };
  }
  if (shape.kind === "ellipse") {
    return {
      kind: "ellipse",
      key,
      cx: shape.cx,
      cy: shape.cy,
      rx: shape.rx,
      ry: shape.ry,
      fill: style.fill,
      strokeWidth: style.strokeWidth,
    };
  }
  return {
    kind: "polyline",
    key,
    points: shape.points.map(([x, y]) => `${x},${y}`).join(" "),
    closed: shape.closed,
    fill: style.fill,
    strokeWidth: style.strokeWidth,
  };
}

/** 与小程序 2D 符号同一套几何，输出可直接画在 SVG 里的节点。 */
export function furnitureSvgNodes(furniture: Pick<Furniture, "categoryId" | "width" | "depth" | "presetId">): {
  ink: string;
  nodes: FurnitureSvgNode[];
} {
  return {
    ink: INK,
    nodes: furnitureShapes(furniture as Furniture).map(toNode),
  };
}
