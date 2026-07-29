import { describe, expect, it } from "vitest";

import {
  toOpeningHostIds,
  toOpeningKind,
  toOpeningPoints,
  toOpeningVerticalRange,
} from "../miniprogram/lib/floorplan/parse";

describe("酷家乐开口规范化消费", () => {
  it("优先使用后端规范化后的自身跨度、宿主墙和真实标高", () => {
    const opening = {
      type: "FloorWindow",
      tp: "window",
      opening_kind: "window",
      host_ids: ["wall-1"],
      plan_span: [
        { x: 500, y: 0 },
        { x: 1700, y: 0 },
      ],
      sill_mm: 0,
      head_mm: 2300,
      segmentInfos: [
        {
          hosts: ["stale-wall"],
          curve3d: {
            curves: [
              {
                p0: { x: 0, y: 0, z: 900 },
                p1: { x: 6000, y: 0, z: 900 },
              },
            ],
          },
        },
      ],
    };

    expect(toOpeningKind(opening)).toBe("window");
    expect(toOpeningPoints(opening)).toEqual([
      { x: 500, y: 0 },
      { x: 1700, y: 0 },
    ]);
    expect(toOpeningHostIds(opening)).toEqual(["wall-1", "stale-wall"]);
    expect(toOpeningVerticalRange(opening)).toEqual({ bottom: 0, top: 2300 });
  });

  it("旧快照缺少完整竖向数据时按门窗类别分别回退", () => {
    expect(toOpeningVerticalRange({ tp: "Window", segmentInfos: [] })).toEqual({
      bottom: 900,
      top: 2200,
    });
    expect(toOpeningVerticalRange({ tp: "SlidingDoor", segmentInfos: [] })).toEqual({
      bottom: 0,
      top: 2100,
    });
  });

  it("兼容 singular curve 与 wallId", () => {
    const opening = {
      type: "BayWindow",
      wallId: "wall-2",
      segmentInfos: [
        {
          curve: {
            p0: { x: 2000, y: 0, z: 700 },
            p1: { x: 3200, y: 0, z: 2100 },
          },
        },
      ],
    };

    expect(toOpeningKind(opening)).toBe("window");
    expect(toOpeningPoints(opening)).toEqual([
      { x: 2000, y: 0 },
      { x: 3200, y: 0 },
    ]);
    expect(toOpeningHostIds(opening)).toEqual(["wall-2"]);
    expect(toOpeningVerticalRange(opening)).toEqual({ bottom: 700, top: 2100 });
  });
});
