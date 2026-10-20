import type {
  ExportInput,
  OperationVersionInput,
  OperationVersionProgress,
  PartUpdateInput,
  QuantityComparison,
  QuantityExport,
  QuantityListFilters,
  QuantityOperationVersion,
  QuantityPart,
  QuantityRepository,
  QuantitySheetDetail,
  QuantitySheetListItem,
  QuantitySyncModelComponent,
  QuantitySyncRecord,
  QuantitySyncRecordFilters,
} from "./quantity.types";
import { materialRepository } from "../material/materialRepository";

// SKU 来源统一为物料中心产品：算量匹配直接选用物料中心模块维护的产品数据，
// 价格按产品当前价冻结到运营版本快照。品牌名经物料中心类目/品牌接口解析。
let brandNameCache: Record<string, string> | null = null;

async function resolveBrandName(brandId: string | null): Promise<string> {
  if (!brandId) return "未设置品牌";
  if (!brandNameCache) {
    const brands = (await materialRepository.listBrands()).brands;
    brandNameCache = Object.fromEntries(brands.map((item) => [item.id, item.name]));
  }
  return brandNameCache[brandId] ?? "集采价格表";
}

async function resolveSku(skuId: string) {
  const product = await materialRepository.getSku(skuId);
  return {
    mapped_sku_id: product.id,
    mapped_sku_name: product.name,
    unit_price: product.price ?? null,
    price_list_name: product.brand_name ?? await resolveBrandName(product.brand_id),
  };
}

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
      { id: "part-table", component_id: "component-dining", code: "table-dining", name: "餐桌", quantity: "1", unit: "张", material_tag: "餐桌-橡木", project_product_id: "project-product-table", project_product_code: "DT-03", catalog_code: "P-TABLE-01", product_name: "橡木餐桌", mapped_sku_id: "sku-table-oak", mapped_sku_name: "橡木餐桌", unit_price: "2899.00", subtotal: "2899.00", price_list_name: "2026 运营价目表" },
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
    status: "active",
    model_versions: [
      { id: "model-wj-v1", version_no: 1, model_key: "wangjiang-su-model", source_version: "2026.06.20", status: "completed" },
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
  {
    id: "quantity-sheet-003",
    project_code: "XM-20260625-001",
    name: "翠湖天地精装",
    status: "active",
    model_versions: [
      { id: "model-ch-v1", version_no: 1, model_key: "cuihu-su-model", source_version: "2026.06.25", status: "completed" },
    ],
    operation_versions: [
      { id: "operation-ch-v1", model_version_id: "model-ch-v1", version_no: 1, status: "published" },
    ],
    parts: [
      { id: "part-ch-tile", component_id: "component-ch-living", face_id: "face-ch-floor", code: "tile-living", name: "客厅地砖", quantity: "28.50", unit: "㎡", material_tag: "地砖-浅灰", mapped_sku_id: "sku-tile-gray", mapped_sku_name: "浅灰通体砖", unit_price: "128.00", subtotal: "3648.00", price_list_name: "2026 运营价目表" },
      { id: "part-ch-table", component_id: "component-ch-dining", code: "table-dining", name: "餐桌", quantity: "1", unit: "张", material_tag: "餐桌-橡木", mapped_sku_id: "sku-table-oak", mapped_sku_name: "橡木餐桌", unit_price: "2899.00", subtotal: "2899.00", price_list_name: "2026 运营价目表" },
    ],
    faces: [
      { id: "face-ch-floor", component_id: "component-ch-living", code: "living-floor", material_tag: "地砖-浅灰", area_m2: "26.80" },
    ],
    total_amount: "6547.00",
  },
  {
    id: "quantity-sheet-004",
    project_code: "XM-20260624-001",
    name: "滨江一号主卫",
    status: "active",
    model_versions: [
      { id: "model-bj-v1", version_no: 1, model_key: "binjiang-su-model", source_version: "2026.06.24", status: "completed" },
    ],
    operation_versions: [
      { id: "operation-bj-v1", model_version_id: "model-bj-v1", version_no: 1, status: "draft" },
    ],
    parts: [
      { id: "part-bj-tile", component_id: "component-bj-bath", face_id: "face-bj-floor", code: "tile-bath", name: "卫生间地砖", quantity: "6.20", unit: "㎡", material_tag: "瓷砖-灰", mapped_sku_id: "sku-tile-gray", mapped_sku_name: "浅灰通体砖", unit_price: "128.00", subtotal: "793.60", price_list_name: "2026 运营价目表" },
      { id: "part-bj-paint", component_id: "component-bj-bath", face_id: "face-bj-wall", code: "paint-bath", name: "卫生间墙面漆", quantity: "22.00", unit: "㎡", material_tag: "防水漆-白", notes: "待选防水款" },
    ],
    faces: [
      { id: "face-bj-floor", component_id: "component-bj-bath", code: "bath-floor", material_tag: "瓷砖-灰", area_m2: "5.60" },
      { id: "face-bj-wall", component_id: "component-bj-bath", code: "bath-wall", material_tag: "防水漆-白", area_m2: "21.40" },
    ],
    total_amount: "793.60",
  },
  {
    id: "quantity-sheet-005",
    project_code: "XM-20260623-001",
    name: "西溪公馆全屋",
    status: "active",
    model_versions: [
      { id: "model-xx-v1", version_no: 1, model_key: "xixi-su-model", source_version: "2026.06.23", status: "completed" },
    ],
    operation_versions: [
      { id: "operation-xx-v1", model_version_id: "model-xx-v1", version_no: 1, status: "draft" },
    ],
    parts: [
      { id: "part-xx-tile", component_id: "component-xx-living", face_id: "face-xx-floor", code: "tile-living", name: "客厅地砖", quantity: "30.00", unit: "㎡", material_tag: "地砖-米黄" },
      { id: "part-xx-paint", component_id: "component-xx-living", face_id: "face-xx-wall", code: "paint-living", name: "全屋墙面漆", quantity: "120.00", unit: "㎡", material_tag: "乳胶漆-白" },
      { id: "part-xx-floor", component_id: "component-xx-bedroom", code: "floor-bedroom", name: "卧室地板", quantity: "18.00", unit: "㎡", material_tag: "复合地板" },
    ],
    faces: [
      { id: "face-xx-floor", component_id: "component-xx-living", code: "living-floor", material_tag: "地砖-米黄", area_m2: "29.10" },
    ],
    total_amount: "0.00",
  },
  {
    id: "quantity-sheet-006",
    project_code: "XM-20260621-001",
    name: "钱江府二期",
    status: "active",
    model_versions: [
      { id: "model-qj-v2", version_no: 2, model_key: "qianjiang-su-model", source_version: "2026.06.21", status: "completed" },
      { id: "model-qj-v1", version_no: 1, model_key: "qianjiang-su-model", source_version: "2026.06.18", status: "completed" },
    ],
    operation_versions: [
      { id: "operation-qj-v2", model_version_id: "model-qj-v2", version_no: 2, status: "published" },
      { id: "operation-qj-v1", model_version_id: "model-qj-v1", version_no: 1, status: "draft" },
    ],
    parts: [
      { id: "part-qj-tile", component_id: "component-qj-living", face_id: "face-qj-floor", code: "tile-living", name: "客厅地砖", quantity: "35.00", unit: "㎡", material_tag: "地砖-浅灰", mapped_sku_id: "sku-tile-gray", mapped_sku_name: "浅灰通体砖", unit_price: "128.00", subtotal: "4480.00", price_list_name: "2026 运营价目表" },
      { id: "part-qj-paint", component_id: "component-qj-living", face_id: "face-qj-wall", code: "paint-living", name: "墙面漆", quantity: "80.00", unit: "㎡", material_tag: "乳胶漆-暖白", notes: "色号待确认" },
      { id: "part-qj-table", component_id: "component-qj-dining", code: "table-dining", name: "餐桌", quantity: "1", unit: "张", material_tag: "餐桌-橡木", mapped_sku_id: "sku-table-oak", mapped_sku_name: "橡木餐桌", unit_price: "2899.00", subtotal: "2899.00", price_list_name: "2026 运营价目表" },
      { id: "part-qj-cabinet", component_id: "component-qj-kitchen", code: "cabinet-kitchen", name: "橱柜", quantity: "2.40", unit: "m", material_tag: "橱柜-多层板" },
      { id: "part-qj-door", component_id: "component-qj-bedroom", code: "door-bedroom", name: "室内门", quantity: "3", unit: "樘", material_tag: "门-实木" },
    ],
    faces: [
      { id: "face-qj-floor", component_id: "component-qj-living", code: "living-floor", material_tag: "地砖-浅灰", area_m2: "33.40" },
      { id: "face-qj-wall", component_id: "component-qj-living", code: "living-wall", material_tag: "乳胶漆-暖白", area_m2: "78.20" },
    ],
    total_amount: "7379.00",
  },
];

const mockComponentNames: Record<string, string> = {
  "component-living": "客厅",
  "component-dining": "餐厅",
  "component-wj-bedroom": "主卧",
  "component-ch-living": "客厅",
  "component-ch-dining": "餐厅",
  "component-bj-bath": "卫生间",
  "component-xx-living": "客厅",
  "component-xx-bedroom": "卧室",
  "component-qj-living": "客厅",
  "component-qj-dining": "餐厅",
  "component-qj-kitchen": "厨房",
  "component-qj-bedroom": "主卧",
};

function mockComponentName(componentId: string): string {
  return mockComponentNames[componentId] ?? `组件 ${componentId}`;
}

function enrichMockComponentNames(sheets: QuantitySheetDetail[]): QuantitySheetDetail[] {
  return sheets.map((sheet) => ({
    ...sheet,
    parts: sheet.parts.map((part) => ({
      ...part,
      component_name: part.component_name ?? mockComponentName(part.component_id),
    })),
    faces: (sheet.faces ?? []).map((face) => ({
      ...face,
      component_name: face.component_name ?? mockComponentName(face.component_id),
    })),
  }));
}

// 列表层展示用的元数据：详情响应不携带推送/更新时间与关联方案名，故在此单独维护，便于演示筛选与时间差异。
const sheetListMeta: Record<string, { linked_design_name: string | null; last_synced_at: string | null; updated_at: string | null }> = {
  "quantity-sheet-001": { linked_design_name: "云栖样板间现代轻奢方案", last_synced_at: "2026-06-22T10:30:00Z", updated_at: "2026-06-22T11:00:00Z" },
  "quantity-sheet-002": { linked_design_name: "望江府主卧改造方案", last_synced_at: "2026-06-20T14:12:00Z", updated_at: "2026-06-20T14:30:00Z" },
  "quantity-sheet-003": { linked_design_name: "翠湖天地现代方案", last_synced_at: "2026-06-25T09:15:00Z", updated_at: "2026-06-25T09:40:00Z" },
  "quantity-sheet-004": { linked_design_name: "滨江一号卫生间方案", last_synced_at: "2026-06-24T16:00:00Z", updated_at: "2026-06-25T08:30:00Z" },
  "quantity-sheet-005": { linked_design_name: "西溪公馆全屋方案", last_synced_at: "2026-06-23T11:20:00Z", updated_at: "2026-06-23T11:25:00Z" },
  "quantity-sheet-006": { linked_design_name: "钱江府二期轻奢方案", last_synced_at: "2026-06-21T13:00:00Z", updated_at: "2026-06-26T09:00:00Z" },
};

const sampleExports: Record<string, QuantityExport[]> = {
  "quantity-sheet-001": [
    { id: "export-001", operation_version_id: "operation-v1", format: "pdf", template: "detailed", status: "completed", include_prices: true },
    { id: "export-002", operation_version_id: "operation-v2", format: "excel", template: "simple", status: "completed", include_prices: false },
  ],
  "quantity-sheet-002": [],
};

// 失败推送未落库为算量单，但其原始模型仍可从对应设计成功落库的算量单回溯，
// 用于在详情页展示推送过来的组件结构。
const failedSyncModelSourceSheet: Record<string, string> = {
  "sync-002": "quantity-sheet-001",
  "sync-005": "quantity-sheet-006",
  "sync-009": "quantity-sheet-003",
};

// 从已落库算量单的部件 / 面构造 SU 插件推送的原始模型组件结构（剥离匹配与价格字段）。
function buildSyncModel(sourceSheetId: string | null): QuantitySyncModelComponent[] {
  if (!sourceSheetId) return [];
  const sheet = sampleSheets.find((item) => item.id === sourceSheetId);
  if (!sheet) return [];
  const components = new Map<string, QuantitySyncModelComponent>();
  const ensure = (componentId: string): QuantitySyncModelComponent => {
    let comp = components.get(componentId);
    if (!comp) {
      comp = {
        id: componentId,
        code: componentId,
        name: mockComponentName(componentId),
        component_type: "component_instance",
        faces: [],
        parts: [],
      };
      components.set(componentId, comp);
    }
    return comp;
  };
  for (const face of sheet.faces ?? []) {
    const component = ensure(face.component_id);
    (component.faces ??= []).push({
      id: face.id,
      code: face.code,
      material_tag: face.material_tag,
      area_m2: face.area_m2,
    });
  }
  for (const part of sheet.parts) {
    const component = ensure(part.component_id);
    (component.parts ??= []).push({
      id: part.id,
      face_id: part.face_id ?? null,
      code: part.code,
      name: part.name,
      quantity: part.quantity,
      unit: part.unit,
      material_tag: part.material_tag,
    });
  }
  return Array.from(components.values());
}

// SU 算量插件推送的原始同步记录样本：成功推送落库为算量单，失败推送记录异常原因。
// project_code 与 sampleSheets 对齐，便于从同步记录跳回算量单；失败记录 sheet_id 为 null。
const sampleSyncRecords: QuantitySyncRecord[] = [
  {
    id: "sync-001",
    project_code: "XM-20260618-001",
    sheet_id: "quantity-sheet-001",
    status: "success",
    model_source_version: "2026.06.18",
    component_count: 12,
    face_count: 28,
    part_count: 3,
    duration_ms: 1820,
    error_code: null,
    error_message: null,
    retriable: false,
    synced_at: "2026-06-18T10:30:00Z",
    payload: {
      su_plugin_version: "wangjia-su/1.4.2",
      design_id: "design-yunqi-001",
      design_name: "云栖样板间 A 户型",
      model_key: "yunqi-su-model",
      source_version: "2026.06.18",
      file_size_kb: 8420,
      component_count: 12,
      face_count: 28,
      part_count: 3,
      checksum: "sha256:9a2c1f",
      extras: { sketchup_version: "2024.1", upload_channel: "plugin" },
    },
  },
  {
    id: "sync-002",
    project_code: "XM-20260618-001",
    sheet_id: null,
    status: "failed",
    model_source_version: "2026.06.18",
    component_count: 12,
    face_count: 28,
    part_count: 3,
    duration_ms: 540,
    error_code: "INGEST_FACE_MESH_MISSING",
    error_message: "面 face-floor 缺少网格数据，无法解析算量面。",
    retriable: true,
    synced_at: "2026-06-18T09:12:00Z",
    payload: {
      su_plugin_version: "wangjia-su/1.4.1",
      design_id: "design-yunqi-001",
      design_name: "云栖样板间 A 户型",
      model_key: "yunqi-su-model",
      source_version: "2026.06.18",
      file_size_kb: 8398,
      component_count: 12,
      face_count: 28,
      part_count: 3,
      checksum: "sha256:7bd104",
      extras: { sketchup_version: "2024.1", upload_channel: "plugin", failed_face: "face-floor" },
    },
  },
  {
    id: "sync-003",
    project_code: "XM-20260620-001",
    sheet_id: "quantity-sheet-002",
    status: "success",
    model_source_version: "2026.06.20",
    component_count: 6,
    face_count: 14,
    part_count: 1,
    duration_ms: 1320,
    error_code: null,
    error_message: null,
    retriable: false,
    synced_at: "2026-06-20T15:22:00Z",
    payload: {
      su_plugin_version: "wangjia-su/1.4.2",
      design_id: "design-wangjiang-002",
      design_name: "望江府全屋改造",
      model_key: "wangjiang-su-model",
      source_version: "2026.06.20",
      file_size_kb: 6210,
      component_count: 6,
      face_count: 14,
      part_count: 1,
      checksum: "sha256:3ef9a0",
      extras: { sketchup_version: "2024.0", upload_channel: "plugin" },
    },
  },
  {
    id: "sync-004",
    project_code: "XM-20260621-001",
    sheet_id: "quantity-sheet-006",
    status: "success",
    model_source_version: "2026.06.21",
    component_count: 15,
    face_count: 33,
    part_count: 4,
    duration_ms: 2100,
    error_code: null,
    error_message: null,
    retriable: false,
    synced_at: "2026-06-21T11:05:00Z",
    payload: {
      su_plugin_version: "wangjia-su/1.4.2",
      design_id: "design-qianjiang-006",
      design_name: "钱江府二期",
      model_key: "qianjiang-su-model",
      source_version: "2026.06.21",
      file_size_kb: 9870,
      component_count: 15,
      face_count: 33,
      part_count: 4,
      checksum: "sha256:c0124e",
      extras: { sketchup_version: "2024.1", upload_channel: "plugin" },
    },
  },
  {
    id: "sync-005",
    project_code: "XM-20260621-001",
    sheet_id: null,
    status: "failed",
    model_source_version: "2026.06.21",
    component_count: 15,
    face_count: 33,
    part_count: 4,
    duration_ms: 320,
    error_code: "INGEST_AUTH_TOKEN_INVALID",
    error_message: "SU 插件推送凭证已过期，请重新登录后重试。",
    retriable: true,
    synced_at: "2026-06-21T10:58:00Z",
    payload: {
      su_plugin_version: "wangjia-su/1.4.2",
      design_id: "design-qianjiang-006",
      design_name: "钱江府二期",
      model_key: "qianjiang-su-model",
      source_version: "2026.06.21",
      file_size_kb: 9870,
      component_count: 15,
      face_count: 33,
      part_count: 4,
      checksum: "sha256:c0124e",
      extras: { sketchup_version: "2024.1", upload_channel: "plugin", reason: "token_expired" },
    },
  },
  {
    id: "sync-006",
    project_code: "XM-20260623-001",
    sheet_id: "quantity-sheet-005",
    status: "success",
    model_source_version: "2026.06.23",
    component_count: 9,
    face_count: 22,
    part_count: 3,
    duration_ms: 1540,
    error_code: null,
    error_message: null,
    retriable: false,
    synced_at: "2026-06-23T14:40:00Z",
    payload: {
      su_plugin_version: "wangjia-su/1.4.3",
      design_id: "design-xixi-005",
      design_name: "西溪公馆全屋",
      model_key: "xixi-su-model",
      source_version: "2026.06.23",
      file_size_kb: 7340,
      component_count: 9,
      face_count: 22,
      part_count: 3,
      checksum: "sha256:5aa1bd",
      extras: { sketchup_version: "2024.1", upload_channel: "plugin" },
    },
  },
  {
    id: "sync-007",
    project_code: "XM-20260624-001",
    sheet_id: "quantity-sheet-004",
    status: "success",
    model_source_version: "2026.06.24",
    component_count: 4,
    face_count: 10,
    part_count: 2,
    duration_ms: 980,
    error_code: null,
    error_message: null,
    retriable: false,
    synced_at: "2026-06-24T09:30:00Z",
    payload: {
      su_plugin_version: "wangjia-su/1.4.3",
      design_id: "design-binjiang-004",
      design_name: "滨江一号主卫",
      model_key: "binjiang-su-model",
      source_version: "2026.06.24",
      file_size_kb: 4120,
      component_count: 4,
      face_count: 10,
      part_count: 2,
      checksum: "sha256:18fe77",
      extras: { sketchup_version: "2024.1", upload_channel: "plugin" },
    },
  },
  {
    id: "sync-008",
    project_code: "XM-20260625-001",
    designer_account: "designer01",
    sheet_id: "quantity-sheet-003",
    status: "success",
    model_source_version: "2026.06.25",
    component_count: 8,
    face_count: 19,
    part_count: 2,
    duration_ms: 1260,
    error_code: null,
    error_message: null,
    retriable: false,
    synced_at: "2026-06-25T16:12:00Z",
    payload: {
      su_plugin_version: "wangjia-su/1.4.3",
      design_id: "design-cuihu-003",
      design_name: "翠湖天地精装",
      model_key: "cuihu-su-model",
      source_version: "2026.06.25",
      file_size_kb: 6780,
      component_count: 8,
      face_count: 19,
      part_count: 2,
      checksum: "sha256:e7c5b2",
      extras: { sketchup_version: "2024.1", upload_channel: "plugin" },
    },
  },
  {
    id: "sync-009",
    project_code: "XM-20260625-001",
    sheet_id: null,
    status: "failed",
    model_source_version: "2026.06.25",
    component_count: 8,
    face_count: 19,
    part_count: 2,
    duration_ms: 410,
    error_code: "INGEST_PAYLOAD_TOO_LARGE",
    error_message: "推送数据超过单次最大体积限制，请在 SU 插件中拆分模型后重试。",
    retriable: false,
    synced_at: "2026-06-25T15:50:00Z",
    payload: {
      su_plugin_version: "wangjia-su/1.4.3",
      design_id: "design-cuihu-003",
      design_name: "翠湖天地精装",
      model_key: "cuihu-su-model",
      source_version: "2026.06.25",
      file_size_kb: 26540,
      component_count: 8,
      face_count: 19,
      part_count: 2,
      checksum: "sha256:ff2091",
      extras: { sketchup_version: "2024.1", upload_channel: "plugin", limit_kb: "20480" },
    },
  },
];

for (const [index, record] of sampleSyncRecords.entries()) {
  record.model_version_no = `V${Math.floor(index / 2) + 1}.0`;
  record.update_content = record.status === "failed"
    ? "插件推送失败，待重试"
    : index === 0
      ? "首次同步模型算量数据"
      : "更新模型算量数据";
}

// 为每条同步记录注入推送过来的原始模型组件结构：成功记录取自身 sheet_id，
// 失败记录取 failedSyncModelSourceSheet 回溯（sync-009 因体积超限未解析，留空）。
for (const record of sampleSyncRecords) {
  if (record.id === "sync-009") continue;
  const sourceSheetId = record.sheet_id ?? failedSyncModelSourceSheet[record.id] ?? null;
  record.payload.model = buildSyncModel(sourceSheetId);
}

type PartSnapshot = Partial<Pick<
  QuantityPart,
  "mapped_sku_id" | "mapped_sku_name" | "notes" | "price_list_name" | "quantity" | "subtotal" | "unit_price"
>>;

function clone<T>(value: T): T {
  return JSON.parse(JSON.stringify(value)) as T;
}

function toListItem(
  sheet: QuantitySheetDetail,
  snapshotsByOperation: Record<string, Record<string, PartSnapshot>>,
): QuantitySheetListItem {
  const model = sheet.model_versions[0];
  const operation = sheet.operation_versions[0];
  const snapshots = operation ? snapshotsByOperation[operation.id] ?? {} : {};
  const matchedPartCount = sheet.parts.filter((part) => part.project_product_id || snapshots[part.id]?.mapped_sku_id).length;
  const partCount = sheet.parts.length;
  const meta = sheetListMeta[sheet.id] ?? { linked_design_name: null, last_synced_at: null, updated_at: null };
  return {
    id: sheet.id,
    project_code: sheet.project_code,
    name: sheet.name,
    status: sheet.status,
    linked_design_name: meta.linked_design_name,
    latest_model_version_no: model?.version_no ?? null,
    latest_model_source_version: model?.source_version ?? null,
    latest_operation_version_no: operation?.version_no ?? null,
    latest_operation_status: operation?.status ?? null,
    part_count: partCount,
    matched_part_count: matchedPartCount,
    unmatched_part_count: partCount - matchedPartCount,
    match_rate: partCount > 0 ? Math.round((matchedPartCount / partCount) * 100) : 0,
    total_amount: sheet.total_amount,
    last_synced_at: meta.last_synced_at,
    updated_at: meta.updated_at,
  };
}

function requireSheet(sheets: QuantitySheetDetail[], sheetId: string): QuantitySheetDetail {
  const sheet = sheets.find((item) => item.id === sheetId);
  if (!sheet) throw new Error("算量单不存在");
  return sheet;
}

// 不同运营版本基于不同模型版本复测，算量与价格存在差异；此处为初始快照按版本叠加的差异覆盖，
// 用于在详情页切换运营版本时呈现可感知的明细变化。仅覆盖非匹配字段，不影响 matched_part_count。
const initialSnapshotOverrides: Record<string, Record<string, PartSnapshot>> = {
  // operation-v2（草稿，基于模型 V2 复测）相对 operation-v1（已发布基线）的算量差异
  "operation-v2": {
    "part-tile": { quantity: "30.00", subtotal: "3840.00" },
    "part-paint": { quantity: "72.00" },
  },
};

function createInitialSnapshots(sheets: QuantitySheetDetail[]): Record<string, Record<string, PartSnapshot>> {
  return sheets.reduce<Record<string, Record<string, PartSnapshot>>>((result, sheet) => {
    for (const operation of sheet.operation_versions) {
      const overrides = initialSnapshotOverrides[operation.id] ?? {};
      result[operation.id] = sheet.parts.reduce<Record<string, PartSnapshot>>((parts, part) => {
        parts[part.id] = {
          mapped_sku_id: part.mapped_sku_id,
          mapped_sku_name: part.mapped_sku_name,
          notes: part.notes,
          price_list_name: part.price_list_name,
          quantity: part.quantity,
          subtotal: part.subtotal,
          unit_price: part.unit_price,
          ...clone(overrides[part.id] ?? {}),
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

function computeProgress(
  sheet: QuantitySheetDetail,
  snapshotsByOperation: Record<string, Record<string, PartSnapshot>>,
  operationVersionId: string,
): OperationVersionProgress {
  const snapshots = snapshotsByOperation[operationVersionId] ?? {};
  const partCount = sheet.parts.length;
  const matchedPartCount = sheet.parts.filter((part) => part.project_product_id || snapshots[part.id]?.mapped_sku_id).length;
  return {
    operation_version_id: operationVersionId,
    part_count: partCount,
    matched_part_count: matchedPartCount,
    unmatched_part_count: partCount - matchedPartCount,
    match_rate: partCount > 0 ? Math.round((matchedPartCount / partCount) * 100) : 0,
  };
}

export function createMockQuantityRepository(): QuantityRepository {
  const sheets = enrichMockComponentNames(clone(sampleSheets));
  const exportsBySheet = clone(sampleExports);
  const snapshotsByOperation = createInitialSnapshots(sheets);
  const syncRecords = clone(sampleSyncRecords);
  let exportSequence = 3;
  let operationSequence = 3;

  return {
    async listSheets(filters: QuantityListFilters = {}) {
      const keyword = filters.keyword?.trim().toLowerCase() ?? "";
      const items = sheets
        .filter((sheet) => !filters.status || sheet.status === filters.status)
        .filter((sheet) => !keyword || [sheet.name, sheet.project_code]
          .some((value) => value.toLowerCase().includes(keyword)))
        .map((sheet) => toListItem(sheet, snapshotsByOperation));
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

    async publishOperationVersion(sheetId: string, operationVersionId: string) {
      const sheet = requireSheet(sheets, sheetId);
      const operation = sheet.operation_versions.find((item) => item.id === operationVersionId);
      if (!operation) throw new Error("运营版本不存在");
      if (operation.status !== "draft") throw new Error("仅草稿版本可发布");
      operation.status = "published";
      return clone(operation);
    },

    async listOperationVersionProgress(sheetId: string) {
      const sheet = requireSheet(sheets, sheetId);
      return sheet.operation_versions.map((operation) =>
        computeProgress(sheet, snapshotsByOperation, operation.id),
      );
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
        if (input.sku_id === null) {
          snapshot.mapped_sku_id = null;
          snapshot.mapped_sku_name = null;
          snapshot.unit_price = null;
          snapshot.price_list_name = null;
        } else {
          const resolved = await resolveSku(input.sku_id);
          snapshot.mapped_sku_id = resolved.mapped_sku_id;
          snapshot.mapped_sku_name = resolved.mapped_sku_name;
          snapshot.unit_price = resolved.unit_price;
          snapshot.price_list_name = resolved.price_list_name;
        }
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

    async listSyncRecords(filters: QuantitySyncRecordFilters = {}) {
      const keyword = filters.keyword?.trim().toLowerCase() ?? "";
      const items = syncRecords
        .filter((record) => !filters.status || record.status === filters.status)
        .filter((record) => !keyword
          || record.project_code.toLowerCase().includes(keyword)
          || record.payload.design_name.toLowerCase().includes(keyword))
        // 最近推送排在最前
        .sort((a, b) => b.synced_at.localeCompare(a.synced_at));
      return { total: items.length, items: clone(items) };
    },

    async getSyncRecord(recordId: string) {
      const record = syncRecords.find((item) => item.id === recordId);
      if (!record) throw new Error("同步记录不存在");
      return clone(record);
    },
  };
}
