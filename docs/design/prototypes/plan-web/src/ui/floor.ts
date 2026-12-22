import type { StructureRoomFill } from "@ops-layout/structureCanvas";

export const floorFill = (room: StructureRoomFill) => (room.wood ? "url(#floor-wood)" : room.tile ? "url(#floor-tile)" : room.fill);
