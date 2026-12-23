/** 由 3D 房子配合的几幕，依次对应首页前几屏。 */
export const ACTS = ["hero", "find", "place", "wall", "swap", "look"] as const;

/** 每一幕的进度，0 到 1。 */
export interface Beat {
  enter: number;
  stay: number;
}
