import { describe, expect, it } from "vitest";
import { createMockProjectProductRepository } from "./mockProjectProductRepository";

describe("MockProjectProductRepository", () => {
  it("lists project products and excludes assigned products from the available catalog", async () => {
    const repository = createMockProjectProductRepository();

    await expect(repository.list("project-001")).resolves.toHaveLength(2);
    const available = await repository.listAvailableProducts("project-001");
    expect(available.map((product) => product.id)).not.toContain("catalog-product-001");
    expect(available.map((product) => product.id)).toContain("catalog-product-002");
  });

  it("filters the available catalog by category, brand, and tag", async () => {
    const repository = createMockProjectProductRepository();

    const filterOptions = await repository.listFilterOptions("project-001");
    expect(filterOptions.categoryGroups).toContainEqual({
      name: "基础材料",
      children: ["地面材料", "墙面材料"],
    });
    await expect(repository.listAvailableProducts("project-001", {
      categoryParentName: "基础材料",
    })).resolves.toHaveLength(1);
    await expect(repository.listAvailableProducts("project-001", { categoryName: "墙面材料" }))
      .resolves.toHaveLength(1);
    await expect(repository.listAvailableProducts("project-001", { brandName: "净享家" }))
      .resolves.toHaveLength(1);
    await expect(repository.listAvailableProducts("project-001", { tagName: "环保" }))
      .resolves.toHaveLength(1);
  });

  it("adds a product with a project-specific product code", async () => {
    const repository = createMockProjectProductRepository({ initialProjectProducts: [] });

    const projectProduct = await repository.add("project-001", {
      productId: "catalog-product-001",
      projectProductCode: "CUSTOM-FL-001",
    });

    expect(projectProduct.catalogCode).toBe("MAT-FLOOR-001");
    expect(projectProduct.projectProductCode).toBe("CUSTOM-FL-001");
  });

  it("updates and removes a project product", async () => {
    const repository = createMockProjectProductRepository();
    const [projectProduct] = await repository.list("project-001");

    await repository.updateCode("project-001", projectProduct.id, "UPDATED-001");
    await expect(repository.list("project-001", "UPDATED-001")).resolves.toHaveLength(1);

    await repository.remove("project-001", projectProduct.id);
    await expect(repository.list("project-001", "UPDATED-001")).resolves.toHaveLength(0);
  });

  it("batch adds products with individual project product codes", async () => {
    const repository = createMockProjectProductRepository({ initialProjectProducts: [] });

    const products = await repository.addMany("project-001", [
      { productId: "catalog-product-001", projectProductCode: "BATCH-FL-001" },
      { productId: "catalog-product-002", projectProductCode: "BATCH-WL-001" },
    ]);

    expect(products).toHaveLength(2);
    expect(products.map((product) => product.projectProductCode)).toEqual([
      "BATCH-FL-001",
      "BATCH-WL-001",
    ]);
  });

  it("rejects duplicate project products and project-specific product codes", async () => {
    const repository = createMockProjectProductRepository();

    await expect(repository.add("project-001", { productId: "catalog-product-001" }))
      .rejects.toThrow("该产品已在项目产品库中");
    await expect(repository.updateCode("project-001", "project-product-002", "YQ-FL-001"))
      .rejects.toThrow("项目产品编号已存在");
  });
});
