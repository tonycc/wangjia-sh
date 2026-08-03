import { getNumber } from "./parse";

// 酷家乐结构坐标与墙厚均以毫米为单位。缺失、零值或负值统一按 240mm 兜底，
// 保证 2D、鸟瞰 3D 与门窗宿主墙使用同一口径。
export const DEFAULT_WALL_THICKNESS_MM = 240;

export function resolveWallThicknessMm(value: unknown): number {
  const thickness = getNumber(value);
  return thickness !== null && thickness > 0
    ? thickness
    : DEFAULT_WALL_THICKNESS_MM;
}
