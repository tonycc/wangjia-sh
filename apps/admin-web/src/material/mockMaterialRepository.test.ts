import { describe, expect, it } from "vitest";
import { createMockMaterialRepository } from "./mockMaterialRepository";

describe("mock material repository", () => {
  it("provides engineering categories with material type children", async () => {
    const repository = createMockMaterialRepository();

    const tree = (await repository.listCategories()).categories;
    const equipment = tree.find((item) => item.name === "设备");
    const electrical = tree.find((item) => item.name === "电气");

    expect(tree.map((item) => item.name)).toEqual(["金属", "木作", "涂料", "陶瓷", "设备", "电气"]);
    expect(equipment?.children.map((item) => item.name)).toContain("冰箱");
    expect(equipment?.children.map((item) => item.name)).toContain("净水器");
    expect(electrical?.children.map((item) => item.name)).toContain("灯具");
    expect(electrical?.children.map((item) => item.name)).toContain("开关插座");
  });

  it("keeps category changes in the current mock session", async () => {
    const repository = createMockMaterialRepository();
    const metal = (await repository.listCategories()).categories.find((item) => item.name === "金属");
    expect(metal).toBeTruthy();

    const created = await repository.createCategory({
      code: "custom_metal",
      name: "定制金属件",
      parent_id: metal?.id,
      sort_order: 99,
    });
    await repository.updateCategory(created.id, { name: "定制金属" });

    const updatedMetal = (await repository.listCategories()).categories.find((item) => item.name === "金属");
    expect(updatedMetal?.children.map((item) => item.name)).toContain("定制金属");

    await repository.deleteCategory(created.id);
    const afterDelete = (await repository.listCategories()).categories.find((item) => item.name === "金属");
    expect(afterDelete?.children.map((item) => item.name)).not.toContain("定制金属");
  });

  it("returns product display data for cards and detail pages", async () => {
    const repository = createMockMaterialRepository();

    const product = await repository.getProduct("product-fsl-spotlight-standard");

    expect(product.name).toContain("佛山照明嵌入可调式LED射灯");
    expect(product.system_code).toBe("SYS-c-light-jy-sd1");
    expect(product.model).toBe("标准款");
    expect(product.tags).toEqual(expect.arrayContaining(["灯具", "佛山照明", "集采", "S级"]));
    expect(product.image_url).toMatch(/^data:image\/svg\+xml/);
    expect(product.price).toBe("31.02");
    expect(product.specs.map((item) => item.label)).toContain("产品系列");
  });
});
