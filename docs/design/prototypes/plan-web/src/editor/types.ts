import type { WallStructure } from "@tonycc/plan-editor";

export type Mode = "furniture" | "wall";
export type Selection = { kind: "furniture" | "wall" | "room"; id: string } | null;
export interface WallPen {
  structure: WallStructure;
  thickness: number;
}
export interface Insets {
  top: number;
  right: number;
  bottom: number;
  left: number;
}
export const WALL_TYPES: { value: WallStructure; label: string }[] = [
  { value: "partition", label: "隔墙" },
  { value: "load_bearing", label: "承重墙" },
  { value: "virtual", label: "分区线" },
];
export const WALL_THICKNESS = [120, 200, 240];
export const wallLabel = (structure: WallStructure) => WALL_TYPES.find((item) => item.value === structure)?.label ?? "墙体";
