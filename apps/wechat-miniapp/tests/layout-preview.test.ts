import { describe, expect, it, vi } from "vitest";

import {
  applyFurnitureAssetMap,
  applyRoomMaterialProfile,
  preloadFurnitureAssetMap,
  toLayoutDecorStyle,
} from "../miniprogram/lib/floorplan/layout-preview";
import type { ConfirmRoom, PlanFurniture } from "../miniprogram/lib/floorplan/plan-view";

function furniture(id: string, icon: string, fallbackIcon: string): PlanFurniture {
  return {
    assetClass: "furniture-photo",
    fallbackIcon,
    icon,
    id,
    invalid: false,
    name: "床",
    styleText: "",
  };
}

describe("progressive layout preview assets", () => {
  it("deduplicates remote assets and applies preloaded local paths", async () => {
    const source = "https://assets.example/bed.png";
    const items = [
      furniture("bed-1", source, "/icons/bed.svg"),
      furniture("bed-2", source, "/icons/bed.svg"),
      furniture("desk", "/icons/desk.svg", "/icons/desk.svg"),
    ];
    const loader = vi.fn(async () => "wxfile://cached-bed.png");

    const resolved = await preloadFurnitureAssetMap(items, loader);
    const finalItems = applyFurnitureAssetMap(items, resolved);

    expect(loader).toHaveBeenCalledTimes(1);
    expect(finalItems.map((item) => item.icon)).toEqual([
      "wxfile://cached-bed.png",
      "wxfile://cached-bed.png",
      "/icons/desk.svg",
    ]);
  });

  it("binds the local SVG before final presentation when preload fails", async () => {
    const source = "https://assets.example/sofa.png";
    const items = [furniture("sofa", source, "/icons/sofa.svg")];

    const resolved = await preloadFurnitureAssetMap(items, async () => null);

    expect(applyFurnitureAssetMap(items, resolved)[0].icon).toBe("/icons/sofa.svg");
  });
});

describe("colored plan material profile", () => {
  const room = (hueClass: string): ConfirmRoom => ({
    areaText: "10.00㎡",
    hueClass,
    id: hueClass,
    labelClass: "",
    labelStyleText: "",
    materialSrc: "",
    name: "空间",
    planStyleText: "",
    sortOrder: 0,
    typeClass: "",
  });

  it("maps API style codes to stable presentation variants", () => {
    expect(toLayoutDecorStyle("warm_wood")).toBe("warm-wood");
    expect(toLayoutDecorStyle("light_luxury")).toBe("light-luxury");
    expect(toLayoutDecorStyle("unknown")).toBe("modern-minimal");
  });

  it("uses real wood for dry rooms and tile textures for wet rooms", () => {
    const [living, bedroom, bathroom] = applyRoomMaterialProfile([
      room("room-hue-living"),
      room("room-hue-bedroom"),
      room("room-hue-bath"),
    ], "modern-minimal");

    expect(living.materialSrc).toContain("stone-light.svg");
    expect(bedroom.materialSrc).toContain("wood-floor.jpg");
    expect(bathroom.materialSrc).toContain("tile-light.svg");
  });
});
