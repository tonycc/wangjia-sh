import { describe, expect, it } from "vitest";

import type { StructureSnapshot, WallEditOperation } from "../miniprogram/services/api";
import {
  applyWallEditOperationsLocally,
  countHostedOpenings,
  projectWallMove,
  WallDraftError,
} from "../miniprogram/lib/floorplan/wall-editing";
import { toOpeningPoints, toRoomPoints, toWallPoints } from "../miniprogram/lib/floorplan/parse";

function loop(points: Array<[number, number]>) {
  return {
    curves: points.map((point, index) => ({
      p0: { x: point[0], y: point[1] },
      p1: {
        x: points[(index + 1) % points.length][0],
        y: points[(index + 1) % points.length][1],
      },
      tp: "LS2",
    })),
  };
}

function snapshot(): StructureSnapshot {
  const wall = (
    id: string,
    start: [number, number],
    end: [number, number],
    adjacentRoomIds: string[],
  ) => ({
    adjacent_room_ids: adjacentRoomIds,
    id,
    load_bearing: id === "shared" ? false : true,
    location: {
      p0: { x: start[0], y: start[1] },
      p1: { x: end[0], y: end[1] },
      tp: "LS2",
    },
    wallId: id,
  });
  return {
    edit_revision: 0,
    element_mesh_summary: [],
    floor_plan_snapshot_id: "floorplan",
    id: "snapshot",
    openings: [{
      host_ids: ["shared"],
      id: "door",
      plan_span: [{ x: 4000, y: 1500 }, { x: 4000, y: 2400 }],
    }],
    rooms: [
      { area: 16, name: "客厅", roomContour: loop([[0, 0], [4000, 0], [4000, 4000], [0, 4000]]), roomId: "left" },
      { area: 16, name: "餐厅", roomContour: loop([[4000, 0], [8000, 0], [8000, 4000], [4000, 4000]]), roomId: "right" },
    ],
    walls: [
      wall("left", [0, 0], [0, 4000], ["left"]),
      wall("bottom-left", [0, 0], [4000, 0], ["left"]),
      wall("top-left", [0, 4000], [4000, 4000], ["left"]),
      wall("shared", [4000, 0], [4000, 4000], ["left", "right"]),
      wall("bottom-right", [4000, 0], [8000, 0], ["right"]),
      wall("top-right", [4000, 4000], [8000, 4000], ["right"]),
      wall("right", [8000, 0], [8000, 4000], ["right"]),
    ],
  };
}

describe("wall editing local draft", () => {
  it("projects a drag to the wall normal and moves connected geometry", () => {
    const source = snapshot();
    expect(projectWallMove(source, "shared", 420, 180)).toEqual({ deltaX: 420, deltaY: 0 });
    const operation: WallEditOperation = {
      delta_x_mm: 500,
      delta_y_mm: 0,
      operation_id: "move-1",
      type: "MOVE_WALL",
      wall_id: "shared",
    };

    const result = applyWallEditOperationsLocally(source, [operation]);
    const shared = result.snapshot.walls.find((wall) => wall.id === "shared")!;
    const leftRoom = result.snapshot.rooms.find((room) => room.roomId === "left")!;
    const opening = result.snapshot.openings[0];

    expect(toWallPoints(shared)[0].x).toBe(4500);
    expect(leftRoom.area).toBe(18);
    expect(toRoomPoints(leftRoom)).toContainEqual({ x: 4500, y: 4000 });
    expect(toOpeningPoints(opening)[0].x).toBe(4500);
    expect(source.rooms[0].area).toBe(16);
  });

  it("deletes a shared wall, hosted opening and merges the two rooms", () => {
    const source = snapshot();
    expect(countHostedOpenings(source, "shared")).toBe(1);

    const result = applyWallEditOperationsLocally(source, [{
      operation_id: "delete-1",
      remove_hosted_openings: true,
      type: "DELETE_WALL",
      wall_id: "shared",
    }]);

    expect(result.snapshot.rooms).toHaveLength(1);
    expect(result.snapshot.rooms[0].roomId).toMatch(/^merged-local-/);
    expect(result.snapshot.rooms[0].area).toBe(32);
    expect(result.snapshot.walls.some((wall) => wall.id === "shared")).toBe(false);
    expect(result.snapshot.openings).toHaveLength(0);
    expect(result.removedRoomIds).toEqual(["left", "right"]);
  });

  it("keeps the source intact when a preview would create a tiny room", () => {
    const source = snapshot();
    expect(() => applyWallEditOperationsLocally(source, [{
      delta_x_mm: -3900,
      delta_y_mm: 0,
      operation_id: "move-invalid",
      type: "MOVE_WALL",
      wall_id: "shared",
    }])).toThrowError(WallDraftError);
    expect(source.rooms[0].area).toBe(16);
  });

  it("rejects a move that pushes one room across the opposite outer wall", () => {
    const source = snapshot();
    expect(() => applyWallEditOperationsLocally(source, [{
      delta_x_mm: -5000,
      delta_y_mm: 0,
      operation_id: "move-overlap",
      type: "MOVE_WALL",
      wall_id: "shared",
    }])).toThrowError("移动后空间发生重叠");
  });
});
