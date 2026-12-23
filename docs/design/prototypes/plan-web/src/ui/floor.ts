import type { StructureRoomFill } from "@plan-editor-vue/structureCanvas";

export const floorFill = (room: StructureRoomFill) => (room.wood ? "url(#floor-wood)" : room.tile ? "url(#floor-tile)" : room.fill);
