import { describe, expect, it } from "vitest";

import {
  findNearestCatalogCity,
  locationDistanceKm,
  normalizeCityName,
} from "../miniprogram/lib/location/city-location";

const provinces = [
  {
    cities: [{ name: "广州市" }, { name: "深圳市" }],
  },
  {
    cities: [{ name: "上海市" }],
  },
];

describe("city location matching", () => {
  it("normalizes municipality and city suffixes", () => {
    expect(normalizeCityName("深圳市")).toBe("深圳");
    expect(normalizeCityName("香港特别行政区")).toBe("香港");
  });

  it("matches fuzzy coordinates to a city in the current catalog", () => {
    expect(findNearestCatalogCity(provinces, 22.55, 114.06)).toMatchObject({
      cityIndex: 1,
      cityName: "深圳市",
      provinceIndex: 0,
    });
  });

  it("does not guess when no catalog city is close enough", () => {
    expect(findNearestCatalogCity(provinces, 35.68, 139.69)).toBeNull();
  });

  it("computes zero distance for the same coordinate", () => {
    expect(locationDistanceKm(31.2304, 121.4737, 31.2304, 121.4737)).toBe(0);
  });
});
