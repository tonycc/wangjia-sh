import type { StructureRoomFill } from "@tonycc/plan-editor-vue";

export const floorFill = (room: StructureRoomFill) => (room.wood ? "url(#floor-wood)" : room.tile ? "url(#floor-tile)" : room.fill);
