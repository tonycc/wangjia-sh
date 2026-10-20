// 目录 ID 发布后保持含义；材质比例采用世界毫米，不随房间拉伸。
export const floorMaterials = [
  { id: "floor-wood-1", label: "浅木地板", color: "#e9e0d4", color3d: 0xe3d9cb, width: 180, length: 1200 },
  { id: "floor-wood-2", label: "深木地板", color: "#c4ad91", color3d: 0xc4ad91, width: 180, length: 1200 },
  { id: "floor-tile-1", label: "浅色瓷砖", color: "#e7ece8", color3d: 0xdbe6ea, width: 600, length: 600 },
  { id: "floor-tile-2", label: "灰色瓷砖", color: "#bfc6c5", color3d: 0xbfc6c5, width: 800, length: 800 },
];
// 3D 地面：未单独换过地面的卫生间、阳台、厨房用浅色瓷砖（与 2D 示意图的冷色底一致），其余空间为浅木地板。
const DEFAULT_FLOOR = "floor-wood-1";
export const WET_ROOM_TYPES = new Set(["bathroom", "balcony", "kitchen"]);
export function floorMaterialOf(room: { type: string; floorMaterialId: string }) {
  const id = room.floorMaterialId === DEFAULT_FLOOR && WET_ROOM_TYPES.has(room.type) ? "floor-tile-1" : room.floorMaterialId;
  return floorMaterials.find(m => m.id === id);
}
export const roomTypes = [
  ["bedroom", "卧室"], ["living", "客厅"], ["living_dining", "客餐厅"], ["dining", "餐厅"],
  ["kitchen", "厨房"], ["bathroom", "卫生间"], ["study", "书房"], ["balcony", "阳台"], ["hallway", "过道"], ["unknown", "待确认"], ["window_recess", "附属飘窗"], ["enclosed_recess", "附属封闭凹位"],
].map(([id, label]) => ({ id, label }));
