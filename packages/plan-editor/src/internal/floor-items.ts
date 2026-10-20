import type { Furniture } from "./model";
// 地毯是贴地软装：可压在沙发、茶几、单椅下，不阻挡通行，也不需要使用空间；
// 仍须在房间地面内且不进入门口禁区。放置、诊断、通路与漫游统一使用本判定。
export const isRug = (f: Pick<Furniture, "categoryId">): boolean => f.categoryId === "rug";
