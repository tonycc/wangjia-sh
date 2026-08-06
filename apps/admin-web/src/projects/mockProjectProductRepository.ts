import type {
  AddProjectProductInput,
  ProductCatalogFilter,
  ProductCatalogFilterOptions,
  ProductCatalogItem,
  ProjectProduct,
  ProjectProductRepository,
} from "./projectProduct.types";

interface MockProjectProductRepositoryOptions {
  initialProjectProducts?: ProjectProduct[];
  now?: () => Date;
}

const catalogProducts: ProductCatalogItem[] = [
  {
    id: "catalog-product-001",
    code: "MAT-FLOOR-001",
    name: "浅灰橡木地板",
    categoryParentName: "基础材料",
    categoryName: "地面材料",
    brandName: "木作优选",
    tagNames: ["木地板", "现代简约"],
  },
  {
    id: "catalog-product-002",
    code: "MAT-WALL-001",
    name: "暖白哑光乳胶漆",
    categoryParentName: "基础材料",
    categoryName: "墙面材料",
    brandName: "净享家",
    tagNames: ["环保", "墙面"],
  },
  {
    id: "catalog-product-003",
    code: "MAT-CABINET-001",
    name: "浅木纹定制柜门",
    categoryParentName: "定制家具",
    categoryName: "定制柜体",
    brandName: "木作优选",
    tagNames: ["定制", "收纳"],
  },
  {
    id: "catalog-product-004",
    code: "MAT-LIGHT-001",
    name: "嵌入式线性灯",
    categoryParentName: "照明产品",
    categoryName: "灯具",
    brandName: "光域",
    tagNames: ["照明", "线性"],
  },
  {
    id: "catalog-product-005",
    code: "MAT-SANITARY-001",
    name: "台下盆龙头套装",
    categoryParentName: "卫浴产品",
    categoryName: "卫浴",
    brandName: "清源",
    tagNames: ["卫浴", "五金"],
  },
  {
    id: "catalog-product-006",
    code: "MAT-DOOR-001",
    name: "原木色室内门",
    categoryParentName: "门窗产品",
    categoryName: "门窗",
    brandName: "木作优选",
    tagNames: ["木门", "原木"],
  },
];

const sampleProjectProducts: ProjectProduct[] = [
  {
    id: "project-product-001",
    projectId: "project-001",
    productId: "catalog-product-001",
    catalogCode: "MAT-FLOOR-001",
    productName: "浅灰橡木地板",
    categoryName: "地面材料",
    brandName: "木作优选",
    tagNames: ["木地板", "现代简约"],
    projectProductCode: "YQ-FL-001",
    addedAt: "2026-06-18 11:00",
  },
  {
    id: "project-product-002",
    projectId: "project-001",
    productId: "catalog-product-004",
    catalogCode: "MAT-LIGHT-001",
    productName: "嵌入式线性灯",
    categoryName: "灯具",
    brandName: "光域",
    tagNames: ["照明", "线性"],
    projectProductCode: "YQ-LT-001",
    addedAt: "2026-06-18 11:05",
  },
  {
    id: "project-product-003",
    projectId: "project-002",
    productId: "catalog-product-003",
    catalogCode: "MAT-CABINET-001",
    productName: "浅木纹定制柜门",
    categoryName: "定制柜体",
    brandName: "木作优选",
    tagNames: ["定制", "收纳"],
    projectProductCode: "WJF-CB-001",
    addedAt: "2026-06-20 15:00",
  },
];

function cloneProjectProduct(item: ProjectProduct): ProjectProduct {
  return { ...item, tagNames: [...item.tagNames] };
}

function cloneCatalogProduct(item: ProductCatalogItem): ProductCatalogItem {
  return { ...item, tagNames: [...item.tagNames] };
}

function formatDateTime(date: Date): string {
  const year = date.getFullYear();
  const month = String(date.getMonth() + 1).padStart(2, "0");
  const day = String(date.getDate()).padStart(2, "0");
  const hours = String(date.getHours()).padStart(2, "0");
  const minutes = String(date.getMinutes()).padStart(2, "0");
  return `${year}-${month}-${day} ${hours}:${minutes}`;
}

function matchesSearch(values: string[], search = ""): boolean {
  const keyword = search.trim().toLocaleLowerCase();
  return !keyword || values.some((value) => value.toLocaleLowerCase().includes(keyword));
}

function uniqueValues(values: string[]): string[] {
  return [...new Set(values)].sort((a, b) => a.localeCompare(b, "zh-CN"));
}

export function createMockProjectProductRepository(
  options: MockProjectProductRepositoryOptions = {},
): ProjectProductRepository {
  const now = options.now ?? (() => new Date());
  const projectProducts = (options.initialProjectProducts ?? sampleProjectProducts).map(cloneProjectProduct);
  let nextId = projectProducts.length + 1;

  return {
    async list(projectId: string, search = ""): Promise<ProjectProduct[]> {
      return projectProducts
        .filter((item) => item.projectId === projectId)
        .filter((item) => matchesSearch([
          item.catalogCode,
          item.productName,
          item.categoryName,
          item.brandName,
          item.projectProductCode,
        ], search))
        .map(cloneProjectProduct);
    },

    async listFilterOptions(): Promise<ProductCatalogFilterOptions> {
      const categoryGroups = new Map<string, string[]>();
      for (const item of catalogProducts) {
        const children = categoryGroups.get(item.categoryParentName) ?? [];
        if (!children.includes(item.categoryName)) children.push(item.categoryName);
        categoryGroups.set(item.categoryParentName, children);
      }
      return {
        categories: uniqueValues(catalogProducts.map((item) => item.categoryName)),
        categoryGroups: [...categoryGroups.entries()]
          .sort(([left], [right]) => left.localeCompare(right, "zh-CN"))
          .map(([name, children]) => ({ name, children: uniqueValues(children) })),
        brands: uniqueValues(catalogProducts.map((item) => item.brandName)),
        tags: uniqueValues(catalogProducts.flatMap((item) => item.tagNames)),
      };
    },

    async listAvailableProducts(projectId: string, filter: ProductCatalogFilter = {}): Promise<ProductCatalogItem[]> {
      const assignedProductIds = new Set(
        projectProducts
          .filter((item) => item.projectId === projectId)
          .map((item) => item.productId),
      );
      return catalogProducts
        .filter((item) => !assignedProductIds.has(item.id))
        .filter((item) => matchesSearch([item.code, item.name], filter.keyword))
        .filter((item) => !filter.categoryParentName || item.categoryParentName === filter.categoryParentName)
        .filter((item) => !filter.categoryName || item.categoryName === filter.categoryName)
        .filter((item) => !filter.brandName || item.brandName === filter.brandName)
        .filter((item) => !filter.tagName || item.tagNames.includes(filter.tagName))
        .map(cloneCatalogProduct);
    },

    async add(projectId: string, input: AddProjectProductInput): Promise<ProjectProduct> {
      const [projectProduct] = await this.addMany(projectId, [input]);
      return projectProduct;
    },

    async addMany(projectId: string, inputs: AddProjectProductInput[]): Promise<ProjectProduct[]> {
      if (!inputs.length) return [];
      const assignedProductIds = new Set(
        projectProducts
          .filter((item) => item.projectId === projectId)
          .map((item) => item.productId),
      );
      const assignedCodes = new Set(
        projectProducts
          .filter((item) => item.projectId === projectId && item.projectProductCode)
          .map((item) => item.projectProductCode),
      );
      const selectedProductIds = new Set<string>();
      const selectedCodes = new Set<string>();
      const nextProducts: ProjectProduct[] = [];

      for (const input of inputs) {
        const product = catalogProducts.find((item) => item.id === input.productId);
        if (!product) throw new Error("产品不存在");
        if (assignedProductIds.has(input.productId) || selectedProductIds.has(input.productId)) {
          throw new Error("该产品已在项目产品库中");
        }
        const projectProductCode = input.projectProductCode?.trim() ?? "";
        if (projectProductCode && (assignedCodes.has(projectProductCode) || selectedCodes.has(projectProductCode))) {
          throw new Error("项目产品编号已存在");
        }
        selectedProductIds.add(input.productId);
        if (projectProductCode) selectedCodes.add(projectProductCode);
        nextProducts.push({
          id: `project-product-${String(nextId + nextProducts.length).padStart(3, "0")}`,
          projectId,
          productId: product.id,
          catalogCode: product.code,
          productName: product.name,
          categoryName: product.categoryName,
          brandName: product.brandName,
          tagNames: [...product.tagNames],
          projectProductCode,
          addedAt: formatDateTime(now()),
        });
      }

      nextId += nextProducts.length;
      projectProducts.unshift(...[...nextProducts].reverse());
      return nextProducts.map(cloneProjectProduct);
    },

    async updateCode(
      projectId: string,
      id: string,
      projectProductCode: string,
    ): Promise<ProjectProduct> {
      const index = projectProducts.findIndex(
        (item) => item.projectId === projectId && item.id === id,
      );
      if (index === -1) throw new Error("项目产品不存在");
      const projectProduct = projectProducts[index];
      const normalizedCode = projectProductCode.trim();
      if (normalizedCode && projectProducts.some(
        (item) => item.projectId === projectProduct.projectId
          && item.id !== id
          && item.projectProductCode === normalizedCode,
      )) {
        throw new Error("项目产品编号已存在");
      }
      const updated = { ...projectProduct, projectProductCode: normalizedCode };
      projectProducts[index] = updated;
      return cloneProjectProduct(updated);
    },

    async remove(projectId: string, id: string): Promise<void> {
      const index = projectProducts.findIndex((item) => item.projectId === projectId && item.id === id);
      if (index === -1) throw new Error("项目产品不存在");
      projectProducts.splice(index, 1);
    },
  };
}
