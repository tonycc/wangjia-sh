import type {
  ExportInput,
  OperationVersionInput,
  PartUpdateInput,
  QuantityComparison,
  QuantityExport,
  QuantityListFilters,
  QuantityOperationVersion,
  QuantityPart,
  QuantityRepository,
  QuantitySheetDetail,
  QuantitySheetListItem,
  QuantitySkuCandidate,
  QuantitySyncFailure,
} from "./quantity.types";

const skuCandidates: QuantitySkuCandidate[] = [
  {
    id: "sku-paint-white",
    code: "PAINT-NW-18L",
    name: "净味墙面漆·暖白",
    brandName: "立邦",
    spec: "18L / 桶",
    unit: "桶",
    unitPrice: "368.00",
    priceListName: "2026 运营价目表",
  },
  {
    id: "sku-tile-gray",
    code: "TILE-GR-800",
    name: "浅灰通体砖",
    brandName: "东鹏",
    spec: "800 × 800mm",
    unit: "㎡",
    unitPrice: "128.00",
    priceListName: "2026 运营价目表",
  },
  {
    id: "sku-table-oak",
    code: "TABLE-OAK-1600",
    name: "橡木餐桌",
    brandName: "源氏木语",
    spec: "1600 × 800mm",
    unit: "张",
    unitPrice: "2899.00",
    priceListName: "2026 运营价目表",
  },
];

const sampleSheets: QuantitySheetDetail[] = [
  {
    id: "quantity-sheet-001",
    project_code: "XM-20260618-001",
    name: "云栖样板间",
    status: "active",
    model_versions: [
      { id: "model-v2", version_no: 2, model_key: "yunqi-su-model", source_version: "2026.06.22", status: "completed" },
      { id: "model-v1", version_no: 1, model_key: "yunqi-su-model", source_version: "2026.06.18", status: "completed" },
    ],
    operation_versions: [
      { id: "operation-v2", model_version_id: "model-v2", version_no: 2, status: "draft" },
      { id: "operation-v1", model_version_id: "model-v1", version_no: 1, status: "published" },
    ],
    parts: [
      { id: "part-tile", component_id: "component-living", face_id: "face-floor", code: "tile-living", name: "客厅地砖", quantity: "32.50", unit: "㎡", material_tag: "地砖-浅灰", mapped_sku_id: "sku-tile-gray", mapped_sku_name: "浅灰通体砖", unit_price: "128.00", subtotal: "4160.00", price_list_name: "2026 运营价目表", notes: "含损耗 5%" },
      { id: "part-paint", component_id: "component-living", face_id: "face-wall", code: "paint-living", name: "客厅墙面漆", quantity: "78.00", unit: "㎡", material_tag: "乳胶漆-暖白", notes: "待确认色号" },
      { id: "part-table", component_id: "component-dining", code: "table-dining", name: "餐桌", quantity: "1", unit: "张", material_tag: "餐桌-橡木", mapped_sku_id: "sku-table-oak", mapped_sku_name: "橡木餐桌", unit_price: "2899.00", subtotal: "2899.00", price_list_name: "2026 运营价目表" },
    ],
    faces: [
      { id: "face-floor", component_id: "component-living", code: "living-floor", material_tag: "地砖-浅灰", area_m2: "30.95" },
      { id: "face-wall", component_id: "component-living", code: "living-wall", material_tag: "乳胶漆-暖白", area_m2: "74.28" },
      { id: "face-dining-wall", component_id: "component-dining", code: "dining-wall", material_tag: "乳胶漆-暖白", area_m2: "26.40" },
    ],
    total_amount: "7059.00",
  },
  {
    id: "quantity-sheet-002",
    project_code: "XM-20260620-001",
    name: "望江府全屋改造",
    status: "sync_failed",
    model_versions: [
      { id: "model-wj-v1", version_no: 1, model_key: "wangjiang-su-model", source_version: "2026.06.20", status: "failed" },
    ],
    operation_versions: [
      { id: "operation-wj-v1", model_version_id: "model-wj-v1", version_no: 1, status: "draft" },
    ],
    parts: [
      { id: "part-wj-paint", component_id: "component-wj-bedroom", code: "paint-bedroom", name: "主卧墙面漆", quantity: "45.60", unit: "㎡", material_tag: "乳胶漆-米白" },
    ],
    faces: [
      { id: "face-wj-wall", component_id: "component-wj-bedroom", code: "bedroom-wall", material_tag: "乳胶漆-米白", area_m2: "45.60" },
    ],
    total_amount: "0.00",
  },
];

const sampleExports: Record<string, QuantityExport[]> = {
  "quantity-sheet-001": [
    { id: "export-001", operation_version_id: "operation-v1", format: "pdf", template: "detailed", status: "completed", include_prices: true },
    { id: "export-002", operation_version_id: "operation-v2", format: "excel", template: "simple", status: "completed", include_prices: false },
  ],
  "quantity-sheet-002": [],
};

const sampleFailures: Record<string, QuantitySyncFailure[]> = {
  "quantity-sheet-001": [],
  "quantity-sheet-002": [
    { id: "sync-failure-001", project_code: "XM-20260620-001", error_code: "MODEL_FACE_INCOMPLETE", error_message: "主卧模型缺少墙面面积数据", retriable: true },
  ],
};

type PartSnapshot = Partial<Pick<
  QuantityPart,
  "mapped_sku_id" | "mapped_sku_name" | "notes" | "price_list_name" | "quantity" | "subtotal" | "unit_price"
>>;

function clone<T>(value: T): T {
  return JSON.parse(JSON.stringify(value)) as T;
}

function toListItem(sheet: QuantitySheetDetail): QuantitySheetListItem {
  return {
    id: sheet.id,
    project_code: sheet.project_code,
    name: sheet.name,
    status: sheet.status,
    latest_model_version_no: sheet.model_versions[0]?.version_no ?? null,
    latest_operation_version_no: sheet.operation_versions[0]?.version_no ?? null,
  };
}

function requireSheet(sheets: QuantitySheetDetail[], sheetId: string): QuantitySheetDetail {
  const sheet = sheets.find((item) => item.id === sheetId);
  if (!sheet) throw new Error("算量单不存在");
  return sheet;
}

function createInitialSnapshots(sheets: QuantitySheetDetail[]): Record<string, Record<string, PartSnapshot>> {
  return sheets.reduce<Record<string, Record<string, PartSnapshot>>>((result, sheet) => {
    for (const operation of sheet.operation_versions) {
      result[operation.id] = sheet.parts.reduce<Record<string, PartSnapshot>>((parts, part) => {
        parts[part.id] = {
          mapped_sku_id: part.mapped_sku_id,
          mapped_sku_name: part.mapped_sku_name,
          notes: part.notes,
          price_list_name: part.price_list_name,
          quantity: part.quantity,
          subtotal: part.subtotal,
          unit_price: part.unit_price,
        };
        return parts;
      }, {});
    }
    return result;
  }, {});
}

function requireOperation(sheet: QuantitySheetDetail, operationVersionId?: string): QuantityOperationVersion {
  const operation = operationVersionId
    ? sheet.operation_versions.find((item) => item.id === operationVersionId)
    : sheet.operation_versions[0];
  if (!operation) throw new Error("运营版本不存在");
  return operation;
}

function buildSheetDetail(
  sheet: QuantitySheetDetail,
  snapshotsByOperation: Record<string, Record<string, PartSnapshot>>,
  operationVersionId?: string,
): QuantitySheetDetail {
  const operation = requireOperation(sheet, operationVersionId);
  const operationSnapshots = snapshotsByOperation[operation.id] ?? {};
  const detail = clone(sheet);
  detail.parts = sheet.parts.map((part) => ({
    ...clone(part),
    ...clone(operationSnapshots[part.id] ?? {}),
  }));
  detail.total_amount = detail.parts
    .reduce((total, part) => total + Number(part.subtotal ?? 0), 0)
    .toFixed(2);
  return detail;
}

export function createMockQuantityRepository(): QuantityRepository {
  const sheets = clone(sampleSheets);
  const exportsBySheet = clone(sampleExports);
  const failuresBySheet = clone(sampleFailures);
  const snapshotsByOperation = createInitialSnapshots(sheets);
  let exportSequence = 3;
  let operationSequence = 3;

  return {
    async listSheets(filters: QuantityListFilters = {}) {
      const keyword = filters.keyword?.trim().toLowerCase() ?? "";
      const items = sheets
        .filter((sheet) => !filters.status || sheet.status === filters.status)
        .filter((sheet) => !keyword || [sheet.name, sheet.project_code]
          .some((value) => value.toLowerCase().includes(keyword)))
        .map(toListItem);
      return { total: items.length, items };
    },

    async getSheet(sheetId: string, operationVersionId?: string) {
      return buildSheetDetail(requireSheet(sheets, sheetId), snapshotsByOperation, operationVersionId);
    },

    async createOperationVersion(sheetId: string, input: OperationVersionInput) {
      const sheet = requireSheet(sheets, sheetId);
      const model = sheet.model_versions.find((item) => item.id === input.model_version_id);
      if (!model) throw new Error("模型版本不存在");
      const version: QuantityOperationVersion = {
        id: `operation-mock-${operationSequence}`,
        model_version_id: model.id,
        version_no: Math.max(...sheet.operation_versions.map((item) => item.version_no)) + 1,
        status: "draft",
      };
      operationSequence += 1;
      snapshotsByOperation[version.id] = input.source_operation_version_id
        ? clone(snapshotsByOperation[input.source_operation_version_id] ?? {})
        : {};
      sheet.operation_versions.unshift(version);
      return clone(version);
    },

    async updatePart(sheetId: string, operationVersionId: string, partId: string, input: PartUpdateInput) {
      const sheet = requireSheet(sheets, sheetId);
      requireOperation(sheet, operationVersionId);
      const part = sheet.parts.find((item) => item.id === partId);
      if (!part) throw new Error("部品不存在");
      const operationSnapshots = snapshotsByOperation[operationVersionId] ??= {};
      const snapshot = operationSnapshots[part.id] ??= { quantity: part.quantity };
      if (input.quantity !== undefined) snapshot.quantity = String(input.quantity);
      if (input.notes !== undefined) snapshot.notes = input.notes;
      if (input.sku_id !== undefined) {
        const sku = skuCandidates.find((item) => item.id === input.sku_id);
        if (!sku) throw new Error("SKU 不存在");
        snapshot.mapped_sku_id = sku.id;
        snapshot.mapped_sku_name = sku.name;
        snapshot.unit_price = sku.unitPrice;
        snapshot.price_list_name = sku.priceListName;
      }
      if (snapshot.unit_price !== undefined) {
        snapshot.subtotal = (Number(snapshot.quantity ?? part.quantity) * Number(snapshot.unit_price)).toFixed(2);
      }
      return clone({ ...part, ...snapshot });
    },

    async compareOperations(sheetId: string, leftId: string, rightId: string) {
      const sheet = requireSheet(sheets, sheetId);
      if (!sheet.operation_versions.some((item) => item.id === leftId)
        || !sheet.operation_versions.some((item) => item.id === rightId)) {
        throw new Error("运营版本不存在");
      }
      const comparison: QuantityComparison = {
        added: [],
        deleted: [],
        changed: leftId === rightId ? [] : [{
          key: "part-paint",
          fields: ["mapped_sku_name", "unit_price"],
          before: { mapped_sku_name: "未匹配", unit_price: null },
          after: { mapped_sku_name: "净味墙面漆·暖白", unit_price: "368.00" },
        }],
      };
      return clone(comparison);
    },

    async listExports(sheetId: string) {
      requireSheet(sheets, sheetId);
      return clone(exportsBySheet[sheetId] ?? []);
    },

    async createExport(sheetId: string, input: ExportInput) {
      requireSheet(sheets, sheetId);
      const record: QuantityExport = {
        id: `export-mock-${exportSequence}`,
        operation_version_id: input.operation_version_id,
        format: input.format,
        template: input.template,
        status: "pending",
        include_prices: input.include_prices,
      };
      exportSequence += 1;
      (exportsBySheet[sheetId] ??= []).unshift(record);
      return clone(record);
    },

    async listSyncFailures(sheetId: string) {
      requireSheet(sheets, sheetId);
      return clone(failuresBySheet[sheetId] ?? []);
    },

    async retryFailure(sheetId: string, failureId: string) {
      requireSheet(sheets, sheetId);
      const failure = (failuresBySheet[sheetId] ?? []).find((item) => item.id === failureId);
      if (!failure || !failure.retriable) throw new Error("同步失败项不可重试");
      failure.retriable = false;
      return { sheet_id: sheetId, failure_id: failureId, status: "retried" };
    },

    async searchSkus(keyword = "") {
      const normalized = keyword.trim().toLowerCase();
      return clone(skuCandidates.filter((sku) => !normalized || [sku.code, sku.name, sku.brandName]
        .some((value) => value.toLowerCase().includes(normalized))));
    },
  };
}
