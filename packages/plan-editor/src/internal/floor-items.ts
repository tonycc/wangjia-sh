import data from "./catalog";
import type { Furniture } from "./model";
// 地毯是贴地软装：可压在沙发、茶几、单椅下，不阻挡通行，也不需要使用空间；
// 仍须在房间地面内且不进入门口禁区。放置、诊断、通路与漫游统一使用本判定。
export const isRug = (f: Pick<Furniture, "categoryId">): boolean => f.categoryId === "rug";
const WALL_MOUNTED = new Set(Object.entries(data.categories).filter(([, c]) => "mounting" in c && c.mounting === "wall").map(([id]) => id));
// 墙饰挂在墙上，不占地面：除仍须在房间内以外，不参与地面碰撞、门区、使用空间与通行检查。
export const isWallMounted = (f: Pick<Furniture, "categoryId">): boolean => WALL_MOUNTED.has(f.categoryId);
// 不阻挡地面活动的物件：地面碰撞、使用空间与通行检查统一跳过。
export const clearsFloor = (f: Pick<Furniture, "categoryId">): boolean => isRug(f) || isWallMounted(f);
