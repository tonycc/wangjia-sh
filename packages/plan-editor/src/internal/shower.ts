import type { Furniture } from "./model";
// 显式款式区别开放湿区与有实体围挡的淋浴房；旧款式保持原有碰撞语义。
export const OPEN_SHOWER_PRESET = "shower-open-1";
export const OPEN_SHOWER_NOTE = "采用开放式淋浴区，与洗手及通行空间共用地面";
export const isOpenShower = (f: Furniture): boolean => f.categoryId === "shower" && f.presetId === OPEN_SHOWER_PRESET;
