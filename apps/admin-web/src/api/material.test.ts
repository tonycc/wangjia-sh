import { beforeEach, describe, expect, it, vi } from "vitest";
import { apiUpload } from "./client";
import { uploadMaterialProductImage } from "./material";

vi.mock("./client", () => ({ apiRequest: vi.fn(), apiUpload: vi.fn() }));

describe("product main image API", () => {
  beforeEach(() => vi.mocked(apiUpload).mockReset());

  it("uploads the file as multipart and retains the returned main image", async () => {
    vi.mocked(apiUpload).mockResolvedValue({
      id: "product/1", code: "P-1", name: "龙头", status: "active",
      image_url: "https://images.example.com/main.webp",
    });
    const file = new File(["image"], "main.webp", { type: "image/webp" });

    const product = await uploadMaterialProductImage("product/1", file);

    expect(apiUpload).toHaveBeenCalledOnce();
    const request = vi.mocked(apiUpload).mock.calls[0]![0];
    expect(request.method).toBe("POST");
    expect(request.path).toBe("/api/v1/supply/materials/products/product%2F1/image");
    expect(request.body.get("file")).toBe(file);
    expect([...request.body.keys()]).toEqual(["file"]);
    expect(product.image_url).toBe("https://images.example.com/main.webp");
    expect(product.tags).toEqual([]);
  });
});
