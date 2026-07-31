import { describe, expect, it, vi } from "vitest";

vi.mock("../miniprogram/config/env", () => ({
  env: {
    furnitureModelBaseUrl: "https://example.com/models/",
  },
}));

import {
  FURNITURE_MODEL_FILES,
  resolveFurnitureModel,
} from "../miniprogram/lib/gltf/furniture-models";

describe("家具 GLB 映射", () => {
  it("将淋浴映射到已标定的 shower_cabin 模型", () => {
    expect(resolveFurnitureModel("淋浴")).toEqual({
      file: "shower_cabin",
      offsetDeg: 90,
    });
    expect(FURNITURE_MODEL_FILES).toContain("shower_cabin");
  });

  it("未映射名称继续使用参数化回退模型", () => {
    expect(resolveFurnitureModel("未知家具")).toBeNull();
  });
});
