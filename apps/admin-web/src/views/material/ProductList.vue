<script setup lang="ts">
import { computed, onMounted, ref, watch } from "vue";
import { storeToRefs } from "pinia";
import { useRoute, useRouter } from "vue-router";
import { ElMessage, ElMessageBox, type UploadFile } from "element-plus";
import { Download, MoreFilled, Picture, ZoomIn } from "@element-plus/icons-vue";
import { getErrorMessage } from "../../api/client";
import type {
  CategoryItem,
  ProductBatchCategoryResponse,
  ProductBatchImagesResponse,
  ProductImportResponse,
  ProductImportRowResult,
  ProductImportSkippedRow,
  ImportBatchItem,
  ProductItem,
  SkuItem,
} from "../../api/material";
import { materialRepository } from "../../material/materialRepository";
import { useIdentityStore } from "../../stores/identity";
import { type ProductListTab, useMaterialStore } from "../../stores/material";
import { useWorkflowStore } from "../../stores/workflow";
import ApprovalBatchPanel from "./ApprovalBatchPanel.vue";
import { describeSubmitError } from "./approvalErrors";

const route = useRoute();
const router = useRouter();
const identity = useIdentityStore();
const canWrite = computed(() => identity.hasAnyPermission(
  "material:product:manage",
  "material:write",
  "material:own:write",
));
const ownsCatalog = computed(
  () => identity.hasPermission("material:own:write") && !identity.hasPermission("material:write"),
);
const previewVisible = ref(false);
const previewImageUrls = ref<string[]>([]);
const store = useMaterialStore();
const errorMsg = ref("");
// 筛选/分页状态放在 store,跳转详情页返回后保留
const {
  productListKeyword: keyword,
  productListPrimaryCategoryId: primaryCategoryId,
  productListSecondaryCategoryId: secondaryCategoryId,
  productListBrandId: brandId,
  productListTagId: tagId,
  productListStatusFilter: statusFilter,
  productListCurrentPage: currentPage,
  productListPageSize: pageSize,
  productListViewMode: viewMode,
  productListTab: activeTab,
  productListImportBatchId: importBatchFilter,
} = storeToRefs(store);
const MAX_SUBMIT_PRODUCTS = 1000;
const productTabs: { key: ProductListTab; label: string }[] = [
  { key: "active", label: "已上架" },
  { key: "draft", label: "草稿" },
  { key: "pending", label: "待审核" },
  { key: "rejected", label: "已驳回" },
  { key: "discontinued", label: "已下架" },
];
const isProductTab = computed(() => ["active", "draft", "discontinued"].includes(activeTab.value));
// 待审核 / 已驳回 页签按提审批次统计，由批次接口返回总数
const batchCounts = ref<{ pending: number; rejected: number }>({ pending: 0, rejected: 0 });

/** 产品归属页签：缺省审批状态按已审核处理（兼容旧数据形态） */
function productTabOf(product: ProductItem): ProductListTab {
  const approval = product.approval_status ?? "approved";
  if (approval === "draft") return "draft";
  if (approval === "pending") return "pending";
  if (approval === "rejected") return "rejected";
  return product.status === "active" ? "active" : "discontinued";
}

const tabCounts = computed<Record<ProductListTab, number>>(() => {
  const counts: Record<ProductListTab, number> = {
    active: 0,
    draft: 0,
    pending: batchCounts.value.pending,
    rejected: batchCounts.value.rejected,
    discontinued: 0,
  };
  for (const product of store.products) {
    const tab = productTabOf(product);
    if (tab === "active" || tab === "draft" || tab === "discontinued") counts[tab] += 1;
  }
  return counts;
});

/** 审核中产品不可写；供应商不可改已审核产品 */
function canEditProduct(product: ProductItem) {
  if (!canWrite.value) return false;
  const approval = product.approval_status ?? "approved";
  if (approval === "pending") return false;
  if (approval === "approved" && ownsCatalog.value) return false;
  return true;
}

async function loadBatchCounts() {
  try {
    const [pending, rejected] = await Promise.all([
      materialRepository.listApprovalBatches({ status: "pending", page: 1, page_size: 1 }),
      materialRepository.listApprovalBatches({ status: "rejected", page: 1, page_size: 1 }),
    ]);
    batchCounts.value = { pending: pending.total, rejected: rejected.total };
  } catch {
    // 计数失败不阻断产品列表；页签内列表会单独报错
  }
}

function switchTab(tab: ProductListTab) {
  if (activeTab.value === tab) return;
  activeTab.value = tab;
}

const workflow = useWorkflowStore();

async function refreshApprovalState() {
  await Promise.all([
    store.loadProducts(),
    store.loadImportBatches(),
    loadBatchCounts(),
    workflow.refreshPendingCount(),
  ]);
}

const submittingApproval = ref(false);
const draftSelection = computed(() => productSelection.value
  .filter((product) => productTabOf(product) === "draft"));

function productNameMap() {
  return new Map(store.products.map((product) => [product.id, product]));
}

async function submitDraftSelection() {
  const ids = draftSelection.value.map((product) => product.id);
  if (ids.length === 0) return;
  if (ids.length > MAX_SUBMIT_PRODUCTS) {
    errorMsg.value = `单个批次最多提交 ${MAX_SUBMIT_PRODUCTS} 款产品，请分批提交`;
    return;
  }
  try {
    await ElMessageBox.confirm(`将选中的 ${ids.length} 款草稿打包为一个批次提交审核，审核期间不可修改。确认提交？`, "提交审核", {
      type: "warning",
      confirmButtonText: "提交审核",
      cancelButtonText: "取消",
    });
  } catch {
    return;
  }
  await runSubmit({ product_ids: ids });
}

async function submitImportBatch(batch: ImportBatchItem) {
  try {
    await ElMessageBox.confirm(
      `将导入批次 ${batch.batch_no} 中 ${batch.draft_count} 款待提审草稿整批提交审核。确认提交？`,
      "整批提交审核",
      { type: "warning", confirmButtonText: "提交审核", cancelButtonText: "取消" },
    );
  } catch {
    return;
  }
  await runSubmit({ import_batch_id: batch.id });
}

async function runSubmit(body: Parameters<typeof store.submitApprovalBatch>[0]) {
  submittingApproval.value = true;
  errorMsg.value = "";
  try {
    const batch = await store.submitApprovalBatch(body);
    productSelection.value = [];
    if (importBatchFilter.value && body.import_batch_id === importBatchFilter.value) importBatchFilter.value = "";
    await Promise.all([loadBatchCounts(), workflow.refreshPendingCount()]);
    ElMessage.success(batch.status === "approved"
      ? `批次 ${batch.batch_no} 已免审通过并上架`
      : `已提交审核，批次号 ${batch.batch_no}`);
  } catch (error) {
    errorMsg.value = describeSubmitError(error, productNameMap());
    await store.loadProducts();
  } finally {
    submittingApproval.value = false;
  }
}

function viewImportBatchDrafts(batch: ImportBatchItem) {
  activeTab.value = "draft";
  importBatchFilter.value = batch.id;
}

function goToImportedDrafts() {
  const batchId = importResult.value?.import_batch_id;
  importDialogVisible.value = false;
  activeTab.value = "draft";
  importBatchFilter.value = batchId ?? "";
}
const viewModeOptions = [
  { label: "列表视图", value: "table" },
  { label: "图片视图", value: "grid" },
];
const UNCATEGORIZED_VALUE = "__uncategorized__";
const submitting = ref(false);

const dialogVisible = ref(false);
const dialogIsEdit = ref(false);
const dialogId = ref("");
const dialogName = ref("");
const dialogModel = ref("");
const dialogPrimaryCategoryId = ref("");
const dialogCategoryId = ref("");
const dialogBrandId = ref("");
const dialogDescription = ref("");
const dialogIsDeliveryStandard = ref<boolean | null>(null);
const dialogIsCentralized = ref<boolean | null>(null);
const dialogRemark = ref("");
const dialogPrice = ref("");
const dialogValidUntil = ref<string | null>(null);
const dialogInitialValidUntil = ref<string | null>(null);
const dialogStatus = ref<"active" | "discontinued">("active");
// 仅已审核产品允许在编辑弹窗中切换上下架
const dialogStatusEditable = ref(false);
const dialogTagIds = ref<string[]>([]);
const dialogSkuName = ref("");
const dialogSkuNameCustomized = ref(false);
const dialogSkuSpec = ref("");
const dialogSkuUnit = ref("");

const deleteDialogVisible = ref(false);
const deleteProductTarget = ref<ProductItem | null>(null);
const deleteProductSkus = ref<SkuItem[]>([]);
const deleteSkusLoading = ref(false);
const deleteSkusError = ref("");
const deleteSubmitting = ref(false);

// ---- 产品导入 ----
interface ImportRowState {
  row_no: number;
  source_code: string | null;
  section: string | null;
  name: string;
  model: string | null;
  usage: string | null;
  brand_name: string | null;
  spec: string | null;
  price: string;
  valid_until: string;
  invalid_valid_until_raw: string | null;
  image_filename?: string | null;
  image_preview_url?: string | null;
  temp_image_key?: string | null;
  is_delivery_standard: boolean | null;
  is_centralized: boolean | null;
  remark: string | null;
  error: string | null;
  unit: string;
}

const importDialogVisible = ref(false);
const importStep = ref<"upload" | "preview" | "result">("upload");
const importFile = ref<File | null>(null);
const importFileName = ref("");
const importParsing = ref(false);
const importSubmitting = ref(false);
const importError = ref("");
const importRows = ref<ImportRowState[]>([]);
const importSkipped = ref<ProductImportSkippedRow[]>([]);
const importResult = ref<ProductImportResponse | null>(null);
const downloadingTemplate = ref(false);

// ---- 批量上传图片 ----
const batchImageDialogVisible = ref(false);
const batchImageStep = ref<"upload" | "result">("upload");
const batchImageFile = ref<File | null>(null);
const batchImageFileName = ref("");
const batchImageUploading = ref(false);
const batchImageError = ref("");
const batchImageResult = ref<ProductBatchImagesResponse | null>(null);

// ---- 批量设置类目 ----
const productSelection = ref<ProductItem[]>([]);
const batchDialogVisible = ref(false);
const batchCategoryPath = ref<string[]>([]);
const batchSubmitting = ref(false);
const batchError = ref("");
const batchResult = ref<ProductBatchCategoryResponse | null>(null);
const cascaderProps = { value: "id", label: "name" };
const importUnitOptions = [
  { label: "件", value: "piece" },
  { label: "套", value: "set" },
  { label: "米", value: "m" },
  { label: "平方米", value: "m2" },
  { label: "箱", value: "box" },
];

const primaryCategories = computed(() => store.categoryTree);
const secondaryCategories = computed(() => {
  if (!primaryCategoryId.value) {
    return store.categoryTree.flatMap((category) => category.children);
  }
  return store.categoryTree.find((category) => category.id === primaryCategoryId.value)?.children ?? [];
});
// 二级筛选的"未设置"选项:一级为全部或未设置时可筛未维护类目的产品;一级为具体类目时不可能存在空类目产品,不展示该项
const secondaryHasUncategorizedOption = computed(
  () => !primaryCategoryId.value || primaryCategoryId.value === UNCATEGORIZED_VALUE,
);
const allSecondaryCategories = computed(() => store.categoryTree.flatMap((category) => category.children));
const dialogSecondaryCategories = computed(
  () => store.categoryTree.find(
    (category) => category.id === dialogPrimaryCategoryId.value,
  )?.children ?? [],
);
const activeTagGroups = computed(() => store.tagGroups.filter((group) => group.status === "active"));

const categoryById = computed(() => new Map(
  allSecondaryCategories.value.map((category) => [category.id, category]),
));
const categoryParentById = computed(() => {
  const result = new Map<string, CategoryItem>();
  for (const parent of store.categoryTree) {
    for (const child of parent.children) result.set(child.id, parent);
  }
  return result;
});
const brandById = computed(() => new Map(store.brands.map((brand) => [brand.id, brand])));

function categoryPathLabel(categoryId: string | null) {
  if (!categoryId) return "未设置";
  const parent = categoryParentById.value.get(categoryId);
  const child = categoryById.value.get(categoryId);
  if (!parent && !child) return "—";
  return `${parent?.name || "—"} / ${child?.name || "—"}`;
}

function getBrandName(brandIdValue: string | null) {
  if (!brandIdValue) return "未设置品牌";
  return brandById.value.get(brandIdValue)?.name || "—";
}

function formatTime(value?: string | null) {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "—";
  const parts = new Intl.DateTimeFormat("zh-CN", {
    timeZone: "Asia/Shanghai",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    hourCycle: "h23",
  }).formatToParts(date);
  const get = (type: Intl.DateTimeFormatPartTypes) => parts.find((part) => part.type === type)?.value ?? "";
  return `${get("year")}-${get("month")}-${get("day")} ${get("hour")}:${get("minute")}`;
}

function todayIsoDate() {
  const parts = new Intl.DateTimeFormat("zh-CN", {
    timeZone: "Asia/Shanghai",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).formatToParts(new Date());
  const get = (type: Intl.DateTimeFormatPartTypes) => parts.find((part) => part.type === type)?.value ?? "";
  return `${get("year")}-${get("month")}-${get("day")}`;
}

function disablePastDate(date: Date) {
  const localIso = `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, "0")}-${String(date.getDate()).padStart(2, "0")}`;
  return localIso < todayIsoDate();
}

function isValidIsoDate(value: string) {
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(value);
  if (!match) return false;
  const year = Number(match[1]);
  const month = Number(match[2]);
  const day = Number(match[3]);
  const parsed = new Date(Date.UTC(year, month - 1, day));
  return parsed.getUTCFullYear() === year
    && parsed.getUTCMonth() + 1 === month
    && parsed.getUTCDate() === day;
}

function normalizePriceText(raw: string) {
  return raw.trim().replace(/[¥￥,\s元]/g, "");
}

watch(dialogName, (name) => {
  if (!dialogIsEdit.value && !dialogSkuNameCustomized.value) {
    dialogSkuName.value = name;
  }
});

const filteredProducts = computed(() => {
  const normalizedKeyword = keyword.value.trim().toLocaleLowerCase();
  const primaryLeafIds = new Set(
    primaryCategories.value.find((category) => category.id === primaryCategoryId.value)
      ?.children.map((category) => category.id) ?? [],
  );
  const uncategorizedOnly = primaryCategoryId.value === UNCATEGORIZED_VALUE
    || secondaryCategoryId.value === UNCATEGORIZED_VALUE;
  return store.products.filter((product) => {
    if (productTabOf(product) !== activeTab.value) return false;
    if (activeTab.value === "draft" && importBatchFilter.value
      && product.import_batch_id !== importBatchFilter.value) return false;
    if (normalizedKeyword
      && !product.name.toLocaleLowerCase().includes(normalizedKeyword)
      && !product.code.toLocaleLowerCase().includes(normalizedKeyword)
      && !(product.model ?? "").toLocaleLowerCase().includes(normalizedKeyword)) return false;
    if (uncategorizedOnly) {
      if (product.category_id !== null) return false;
    } else {
      if (secondaryCategoryId.value && product.category_id !== secondaryCategoryId.value) return false;
      if (primaryCategoryId.value && !primaryLeafIds.has(product.category_id ?? "")) return false;
    }
    if (brandId.value && product.brand_id !== brandId.value) return false;
    if (tagId.value && !product.tags.some((tag) => tag.id === tagId.value)) return false;
    if (statusFilter.value === "expired") {
      if (!product.is_expired) return false;
    } else if (statusFilter.value === "active") {
      if (product.is_expired) return false;
    }
    return true;
  });
});

const pagedProducts = computed(() => {
  const start = (currentPage.value - 1) * pageSize.value;
  return filteredProducts.value.slice(start, start + pageSize.value);
});

const productSpecs = ref<Record<string, string>>({});

function getProductSpec(product: ProductItem) {
  if (product.specs !== undefined) {
    return product.specs?.trim() || "-";
  }
  return productSpecs.value[product.id] ?? "加载中…";
}

// 列表数据刷新后清空兜底缓存，避免展示旧规格
watch(() => store.products, () => {
  productSpecs.value = {};
});

watch(pagedProducts, async (products, _previous, onCleanup) => {
  let cancelled = false;
  onCleanup(() => { cancelled = true; });
  // 后端已直接聚合 specs 时无需额外请求；仅对未携带 specs 且尚未缓存的项做兜底拉取
  const missing = products.filter(
    (product) => product.specs === undefined
      && (productSpecs.value[product.id] === undefined || productSpecs.value[product.id] === "加载失败"),
  );
  if (!missing.length) return;
  await Promise.all(missing.map(async (product) => {
    try {
      const skus = await store.listProductSkus(product.id);
      const specs = [...new Set(skus.map((sku) => sku.spec?.trim()).filter(Boolean))];
      if (!cancelled) productSpecs.value[product.id] = specs.join("；") || "-";
    } catch {
      if (!cancelled) productSpecs.value[product.id] = "加载失败";
    }
  }));
}, { immediate: true });

watch(
  [keyword, primaryCategoryId, secondaryCategoryId, brandId, tagId, statusFilter, pageSize, activeTab, importBatchFilter],
  () => {
    currentPage.value = 1;
  },
);

watch(activeTab, () => {
  productSelection.value = [];
});

watch(
  () => filteredProducts.value.length,
  (total) => {
    const maxPage = Math.max(1, Math.ceil(total / pageSize.value));
    if (currentPage.value > maxPage) currentPage.value = maxPage;
  },
);

function selectPrimaryCategory(value: string) {
  primaryCategoryId.value = value;
  secondaryCategoryId.value = value === UNCATEGORIZED_VALUE ? UNCATEGORIZED_VALUE : "";
}

function selectSecondaryCategory(value: string) {
  secondaryCategoryId.value = value;
  // 二级选择"未设置"时同步一级为"未设置",保持筛选状态一致
  if (value === UNCATEGORIZED_VALUE) {
    primaryCategoryId.value = UNCATEGORIZED_VALUE;
  }
}

function selectDialogPrimaryCategory(value: string) {
  dialogPrimaryCategoryId.value = value;
  dialogCategoryId.value = "";
}

function openCreate() {
  dialogIsEdit.value = false;
  dialogId.value = "";
  const selectedParent = categoryParentById.value.get(secondaryCategoryId.value);
  const filterPrimaryId = primaryCategoryId.value === UNCATEGORIZED_VALUE
    ? ""
    : primaryCategoryId.value;
  dialogPrimaryCategoryId.value = selectedParent?.id || filterPrimaryId;
  dialogName.value = "";
  dialogModel.value = "";
  dialogCategoryId.value = selectedParent ? secondaryCategoryId.value : "";
  dialogBrandId.value = brandId.value;
  dialogDescription.value = "";
  dialogIsDeliveryStandard.value = null;
  dialogIsCentralized.value = null;
  dialogRemark.value = "";
  dialogPrice.value = "";
  dialogValidUntil.value = null;
  dialogInitialValidUntil.value = null;
  dialogStatus.value = "active";
  dialogStatusEditable.value = false;
  dialogTagIds.value = [];
  dialogSkuNameCustomized.value = false;
  dialogSkuName.value = "";
  dialogSkuSpec.value = "";
  dialogSkuUnit.value = "";
  dialogVisible.value = true;
}

function openEdit(product: ProductItem) {
  dialogIsEdit.value = true;
  dialogId.value = product.id;
  dialogName.value = product.name;
  dialogModel.value = product.model || "";
  dialogPrimaryCategoryId.value = product.category_id
    ? categoryParentById.value.get(product.category_id)?.id || ""
    : "";
  dialogCategoryId.value = product.category_id || "";
  dialogBrandId.value = product.brand_id || "";
  dialogDescription.value = product.description || "";
  dialogIsDeliveryStandard.value = product.is_delivery_standard;
  dialogIsCentralized.value = product.is_centralized;
  dialogRemark.value = product.remark || "";
  dialogValidUntil.value = product.valid_until || null;
  dialogInitialValidUntil.value = product.valid_until || null;
  dialogStatus.value = product.status === "discontinued" ? "discontinued" : "active";
  dialogStatusEditable.value = (product.approval_status ?? "approved") === "approved" && !ownsCatalog.value;
  dialogTagIds.value = product.tags.map((tag) => tag.id);
  dialogVisible.value = true;
}

async function submitProduct() {
  errorMsg.value = "";
  if (!dialogName.value.trim()) {
    errorMsg.value = "请填写产品名称";
    return;
  }
  if (ownsCatalog.value && !dialogBrandId.value) {
    errorMsg.value = "请选择本供应商的品牌";
    return;
  }
  if (!dialogIsEdit.value) {
    if (
      !dialogPrimaryCategoryId.value
      || !dialogCategoryId.value
      || !dialogSkuName.value.trim()
      || !dialogSkuUnit.value.trim()
    ) {
      errorMsg.value = "请填写产品名称、一级类目、二级类目以及首个 SKU 的名称和单位";
      return;
    }
  } else if (dialogPrimaryCategoryId.value && !dialogCategoryId.value) {
    // 编辑时类目可保持为空(导入产品暂未维护);选择了一级类目则必须选二级类目
    errorMsg.value = "请选择二级类目";
    return;
  }
  const normalizedPrice = dialogPrice.value.trim();
  if (!dialogIsEdit.value && ownsCatalog.value && !normalizedPrice) {
    errorMsg.value = "请填写价格";
    return;
  }
  if (normalizedPrice && !/^\d+(\.\d{1,2})?$/.test(normalizedPrice)) {
    errorMsg.value = "价格必须是大于等于 0 的数字，最多保留两位小数";
    return;
  }
  const normalizedValidUntil = (dialogValidUntil.value || "").trim() || null;
  if (ownsCatalog.value && !normalizedValidUntil) {
    errorMsg.value = "请选择有效期";
    return;
  }
  if (normalizedValidUntil) {
    if (!isValidIsoDate(normalizedValidUntil)) {
      errorMsg.value = "有效期格式无效，请选择有效日期";
      return;
    }
    const changedValidity = !dialogIsEdit.value || normalizedValidUntil !== dialogInitialValidUntil.value;
    if (changedValidity && normalizedValidUntil < todayIsoDate()) {
      errorMsg.value = "产品有效期不能早于今天";
      return;
    }
  }
  submitting.value = true;
  try {
    if (dialogIsEdit.value) {
      const payload: Parameters<typeof store.editProduct>[1] = {
        name: dialogName.value,
        model: dialogModel.value.trim() || null,
        brand_id: dialogBrandId.value || null,
        description: dialogDescription.value || null,
        is_delivery_standard: dialogIsDeliveryStandard.value,
        is_centralized: dialogIsCentralized.value,
        remark: dialogRemark.value || null,
        valid_until: normalizedValidUntil,
        status: dialogStatus.value,
        tag_ids: dialogTagIds.value,
      };
      // 空类目时省略 category_id,保留后端既有值;不允许通过编辑清空类目
      if (dialogCategoryId.value) {
        payload.category_id = dialogCategoryId.value;
      }
      await store.editProduct(dialogId.value, payload);
    } else {
      await store.addProduct({
        name: dialogName.value,
        model: dialogModel.value.trim() || null,
        category_id: dialogCategoryId.value,
        brand_id: dialogBrandId.value || null,
        description: dialogDescription.value || null,
        is_delivery_standard: dialogIsDeliveryStandard.value,
        is_centralized: dialogIsCentralized.value,
        remark: dialogRemark.value || null,
        price: normalizedPrice || null,
        valid_until: normalizedValidUntil,
        tag_ids: dialogTagIds.value,
        initial_sku: {
          name: dialogSkuName.value,
          spec: dialogSkuSpec.value || null,
          unit: dialogSkuUnit.value,
        },
      });
    }
    dialogVisible.value = false;
  } catch (error) {
    errorMsg.value = getErrorMessage(error);
  } finally {
    submitting.value = false;
  }
}

async function removeProduct(product: ProductItem) {
  deleteProductTarget.value = product;
  deleteProductSkus.value = [];
  deleteSkusError.value = "";
  deleteDialogVisible.value = true;
  deleteSkusLoading.value = true;
  try {
    deleteProductSkus.value = await store.listProductSkus(product.id);
  } catch (error) {
    deleteSkusError.value = getErrorMessage(error);
  } finally {
    deleteSkusLoading.value = false;
  }
}

async function confirmDeleteProduct() {
  const product = deleteProductTarget.value;
  if (!product || deleteSkusLoading.value || deleteSkusError.value) return;
  deleteSubmitting.value = true;
  errorMsg.value = "";
  try {
    await store.removeProduct(product.id);
    deleteDialogVisible.value = false;
  } catch (error) {
    errorMsg.value = getErrorMessage(error);
  } finally {
    deleteSubmitting.value = false;
  }
}

function resetDeleteDialog() {
  deleteProductTarget.value = null;
  deleteProductSkus.value = [];
  deleteSkusError.value = "";
  deleteSkusLoading.value = false;
}

function skuStatusLabel(status: string) {
  return status === "active" ? "启用" : "已停用";
}

// ---- 产品导入 ----
async function handleDownloadTemplate() {
  downloadingTemplate.value = true;
  try {
    const blob = await store.downloadImportTemplate();
    const url = window.URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = "产品导入模版.zip";
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
    window.URL.revokeObjectURL(url);
    ElMessage.success("模版下载成功");
  } catch (err) {
    ElMessage.error(getErrorMessage(err) || "下载模版失败");
  } finally {
    downloadingTemplate.value = false;
  }
}

function openImport() {
  importDialogVisible.value = true;
  importStep.value = "upload";
  importFile.value = null;
  importFileName.value = "";
  importError.value = "";
  importRows.value = [];
  importSkipped.value = [];
  importResult.value = null;
}

function onImportFileChange(uploadFile: UploadFile) {
  if (uploadFile.raw) {
    importFile.value = uploadFile.raw;
    importFileName.value = uploadFile.name;
  }
  importError.value = "";
}

async function parseImportFile() {
  if (!importFile.value) {
    importError.value = "请先选择要导入的 Excel 或 ZIP 压缩包";
    return;
  }
  importParsing.value = true;
  importError.value = "";
  try {
    const preview = await store.previewImport(importFile.value);
    importRows.value = (preview.rows ?? []).map((row) => {
      const rawValidUntil = (row.valid_until ?? "").trim();
      const validUntilIsValid = !rawValidUntil || isValidIsoDate(rawValidUntil);
      return {
        row_no: row.row_no,
        source_code: row.source_code ?? null,
        section: row.section ?? null,
        name: row.name ?? "",
        model: row.model ?? null,
        usage: row.usage ?? null,
        brand_name: row.brand_name ?? null,
        spec: row.spec ?? null,
        price: row.price ?? "",
        valid_until: validUntilIsValid ? rawValidUntil : "",
        invalid_valid_until_raw: validUntilIsValid ? null : rawValidUntil,
        image_filename: row.image_filename ?? null,
        image_preview_url: row.image_preview_url ?? null,
        temp_image_key: row.temp_image_key ?? null,
        is_delivery_standard: row.is_delivery_standard ?? null,
        is_centralized: row.is_centralized ?? null,
        remark: row.remark ?? null,
        error: row.error ?? null,
        unit: "piece",
      };
    });
    importSkipped.value = preview.skipped ?? [];
    importStep.value = "preview";
  } catch (error) {
    importError.value = getErrorMessage(error);
  } finally {
    importParsing.value = false;
  }
}

function importRowValidationError(row: ImportRowState) {
  const errors: string[] = [];
  if (!row.name.trim()) {
    errors.push("缺少名称");
  }
  const cleanedPrice = normalizePriceText(row.price);
  if (!cleanedPrice) {
    if (ownsCatalog.value) errors.push("缺少价格");
  } else if (!/^\d+(\.\d{1,2})?$/.test(cleanedPrice)) {
    errors.push("价格格式无效");
  }
  const validity = (row.valid_until || "").trim();
  if (!validity) {
    if (row.invalid_valid_until_raw) {
      errors.push(`有效期格式无效（原值：${row.invalid_valid_until_raw}）`);
    } else if (ownsCatalog.value) {
      errors.push("缺少有效期");
    }
  } else if (!isValidIsoDate(validity)) {
    errors.push("有效期格式无效");
  } else if (validity < todayIsoDate()) {
    errors.push("有效期不能早于今天");
  }
  if (row.error) {
    const imageErrors = row.error
      .split("；")
      .map((part) => part.trim())
      .filter((part) => part.includes("图片处理失败"));
    errors.push(...imageErrors);
  }
  return errors.join("；");
}

// 导入时类目保持为空,后续在列表中批量维护;供应商上传时需同时具备名称、价格与有效日期
const importReadyRows = computed(
  () => importRows.value.filter((row) => !importRowValidationError(row)),
);
const importReadyCount = computed(() => importReadyRows.value.length);
const failedImportRows = computed<ProductImportRowResult[]>(
  () => (importResult.value?.results ?? []).filter((result) => result.status === "failed"),
);

function importRowName(rowNo: number) {
  return importRows.value.find((row) => row.row_no === rowNo)?.name ?? "";
}

async function submitImport() {
  importError.value = "";
  const readyRows = importReadyRows.value;
  if (!readyRows.length) {
    importError.value = ownsCatalog.value
      ? "请至少完善一行的产品名称、价格和有效期"
      : "请至少填写一行的有效产品信息";
    return;
  }
  const items = readyRows.map((row) => ({
    row_no: row.row_no,
    name: row.name.trim(),
    model: row.model || null,
    brand_name: row.brand_name || null,
    sku_name: row.name.trim() || null,
    spec: row.spec || null,
    unit: row.unit || "piece",
    price: normalizePriceText(row.price) || null,
    valid_until: (row.valid_until || "").trim() || null,
    usage: row.usage || null,
    remark: row.remark || null,
    is_delivery_standard: row.is_delivery_standard ?? null,
    is_centralized: row.is_centralized ?? null,
    temp_image_key: row.temp_image_key || null,
  }));
  importSubmitting.value = true;
  try {
    importResult.value = await store.importProducts(items, importFileName.value || null);
    importStep.value = "result";
  } catch (error) {
    importError.value = getErrorMessage(error);
  } finally {
    importSubmitting.value = false;
  }
}

// ---- 批量上传图片 ----
function openBatchImages() {
  batchImageDialogVisible.value = true;
  batchImageStep.value = "upload";
  batchImageFile.value = null;
  batchImageFileName.value = "";
  batchImageError.value = "";
  batchImageResult.value = null;
}

function onBatchImageFileChange(uploadFile: UploadFile) {
  if (uploadFile.raw) {
    batchImageFile.value = uploadFile.raw;
    batchImageFileName.value = uploadFile.name;
  }
  batchImageError.value = "";
}

async function submitBatchImages() {
  if (!batchImageFile.value) {
    batchImageError.value = "请先选择包含图片的 .zip 压缩包";
    return;
  }
  batchImageUploading.value = true;
  batchImageError.value = "";
  try {
    batchImageResult.value = await store.batchUploadProductImages(batchImageFile.value);
    batchImageStep.value = "result";
    if (batchImageResult.value.matched_count > 0) {
      ElMessage.success(`成功更新 ${batchImageResult.value.matched_count} 个产品的主图`);
    }
  } catch (error) {
    batchImageError.value = getErrorMessage(error);
  } finally {
    batchImageUploading.value = false;
  }
}

// ---- 批量设置类目 ----
function onProductSelectionChange(rows: ProductItem[]) {
  productSelection.value = rows;
}

// 图片视图的勾选：与表格一致，只在当前页内有效
const selectedProductIds = computed(() => new Set(productSelection.value.map((product) => product.id)));
const allPagedSelected = computed(
  () => pagedProducts.value.length > 0
    && pagedProducts.value.every((product) => selectedProductIds.value.has(product.id)),
);
const somePagedSelected = computed(
  () => !allPagedSelected.value
    && pagedProducts.value.some((product) => selectedProductIds.value.has(product.id)),
);

function toggleProductSelection(product: ProductItem, checked: boolean) {
  productSelection.value = checked
    ? [...productSelection.value.filter((item) => item.id !== product.id), product]
    : productSelection.value.filter((item) => item.id !== product.id);
}

// 图片视图卡片的属性摘要：品牌 · 型号 · 规格，最多展示两行，空值跳过
function productCardMeta(product: ProductItem) {
  const brand = product.brand_id ? brandById.value.get(product.brand_id)?.name : "";
  const spec = getProductSpec(product);
  const resolvedSpec = spec === "-" || spec === "加载失败" || spec === "加载中…" ? "" : spec;
  return [brand, product.model, resolvedSpec]
    .map((part) => part?.trim())
    .filter(Boolean)
    .join(" · ") || "—";
}

function openImagePreview(imageUrl: string | null | undefined) {
  if (!imageUrl) return;
  previewImageUrls.value = [imageUrl];
  previewVisible.value = true;
}

function closeImagePreview() {
  previewVisible.value = false;
}

function onProductCardCommand(product: ProductItem, command: string) {
  if (command === "edit") openEdit(product);
  else if (command === "delete") void removeProduct(product);
}

function toggleAllPagedSelection(checked: boolean) {
  productSelection.value = checked ? [...pagedProducts.value] : [];
}

// 切换视图时表格会重新挂载，清空勾选避免两边状态不一致
watch(viewMode, () => {
  productSelection.value = [];
});

watch(pagedProducts, (products) => {
  if (viewMode.value !== "grid") return;
  const visibleIds = new Set(products.map((product) => product.id));
  const kept = productSelection.value.filter((product) => visibleIds.has(product.id));
  if (kept.length !== productSelection.value.length) productSelection.value = kept;
});

function openBatchCategoryDialog() {
  if (!productSelection.value.length) return;
  batchDialogVisible.value = true;
  batchCategoryPath.value = [];
  batchError.value = "";
  batchResult.value = null;
}

const failedBatchRows = computed(
  () => (batchResult.value?.results ?? []).filter((result) => result.status === "failed"),
);

function batchProductName(productId: string) {
  return store.products.find((product) => product.id === productId)?.name ?? productId;
}

async function submitBatchCategory() {
  batchError.value = "";
  batchResult.value = null;
  if (batchCategoryPath.value.length < 2) {
    batchError.value = "请选择一级类目和二级类目";
    return;
  }
  const categoryId = batchCategoryPath.value[batchCategoryPath.value.length - 1];
  batchSubmitting.value = true;
  try {
    const result = await store.batchUpdateCategory(
      productSelection.value.map((product) => product.id),
      categoryId,
    );
    if (result.failed > 0) {
      batchResult.value = result;
    } else {
      batchDialogVisible.value = false;
    }
  } catch (error) {
    batchError.value = getErrorMessage(error);
  } finally {
    batchSubmitting.value = false;
  }
}

function openDetail(product: ProductItem) {
  void router.push(`/supply/materials/products/${encodeURIComponent(product.id)}`);
}

function applySecondaryCategoryQuery() {
  const raw = route.query.secondary_category_id;
  const secondaryId = typeof raw === "string" ? raw : "";
  if (!secondaryId) return;
  const parent = categoryParentById.value.get(secondaryId);
  if (!parent) return;
  primaryCategoryId.value = parent.id;
  secondaryCategoryId.value = secondaryId;
}

function applyBrandQuery() {
  const raw = route.query.brand_id;
  const id = typeof raw === "string" ? raw : "";
  if (!id) return;
  brandId.value = id;
  currentPage.value = 1;
}

onMounted(async () => {
  void loadBatchCounts();
  if (canWrite.value) void store.loadImportBatches();
  await Promise.all([
    store.loadProducts(),
    store.loadCategories(),
    store.loadBrands(),
    store.loadTagGroups(),
  ]);
  applySecondaryCategoryQuery();
  applyBrandQuery();
});
</script>

<template>
  <div class="ops-page">
    <el-alert
      v-if="errorMsg || store.error"
      :title="errorMsg || store.error"
      type="error"
      show-icon
      @close="errorMsg = ''; store.clearError()"
    />

    <section class="content-panel filter-panel">
      <div class="status-tabs" data-field="product-tabs">
        <button
          v-for="tab in productTabs"
          :key="tab.key"
          type="button"
          class="status-tab"
          :class="{ active: activeTab === tab.key }"
          :data-tab="tab.key"
          @click="switchTab(tab.key)"
        >
          {{ tab.label }}
          <span class="tab-count">{{ tabCounts[tab.key] }}</span>
        </button>
      </div>
      <div class="filter-bar product-filter-bar">
        <div v-if="isProductTab" class="filter-controls">
        <el-input v-model="keyword" class="keyword-input" clearable placeholder="搜索产品名称或产品编号" />
        <el-select
          :model-value="primaryCategoryId"
          clearable
          data-field="filter-primary-category"
          placeholder="一级类目"
          @update:model-value="selectPrimaryCategory"
        >
          <el-option label="未设置" :value="UNCATEGORIZED_VALUE" />
          <el-option v-for="category in primaryCategories" :key="category.id" :label="category.name" :value="category.id" />
        </el-select>
        <el-select
          :model-value="secondaryCategoryId"
          clearable
          data-field="filter-secondary-category"
          placeholder="二级类目"
          @update:model-value="selectSecondaryCategory"
        >
          <el-option v-if="secondaryHasUncategorizedOption" label="未设置" :value="UNCATEGORIZED_VALUE" />
          <el-option v-for="category in secondaryCategories" :key="category.id" :label="category.name" :value="category.id" />
        </el-select>
        <el-select v-model="brandId" clearable data-field="filter-brand" placeholder="品牌">
          <el-option v-for="brand in store.brands" :key="brand.id" :label="brand.name" :value="brand.id" />
        </el-select>
        <el-select v-model="tagId" clearable placeholder="标签">
          <el-option-group v-for="group in store.tagGroups" :key="group.id" :label="group.name">
            <el-option v-for="tag in group.tags" :key="tag.id" :label="tag.name" :value="tag.id" />
          </el-option-group>
        </el-select>
        <el-select v-if="activeTab !== 'draft'" v-model="statusFilter" clearable placeholder="有效期">
          <el-option label="未过期" value="active" />
          <el-option label="已过期" value="expired" />
        </el-select>
        <el-select
          v-if="activeTab === 'draft'"
          v-model="importBatchFilter"
          clearable
          data-field="filter-import-batch"
          placeholder="全部导入来源"
        >
          <el-option
            v-for="batch in store.importBatches"
            :key="batch.id"
            :label="`${batch.batch_no} · ${batch.source_filename}`"
            :value="batch.id"
          />
        </el-select>
        </div>
        <div v-if="canWrite" class="filter-actions">
          <el-button class="import-button" @click="openImport">导入产品</el-button>
          <el-button class="batch-image-button" @click="openBatchImages">批量上传图片</el-button>
          <el-button
            v-if="isProductTab"
            :disabled="productSelection.length === 0"
            data-action="batch-category"
            @click="openBatchCategoryDialog"
          >
            批量设置类目{{ productSelection.length ? `（${productSelection.length}）` : "" }}
          </el-button>
          <el-button type="primary" class="create-button" @click="openCreate">新建产品</el-button>
        </div>
      </div>
    </section>

    <ApprovalBatchPanel
      v-if="activeTab === 'pending' || activeTab === 'rejected'"
      :key="activeTab"
      :status="activeTab"
      :can-write="canWrite"
      @changed="refreshApprovalState"
      @edit-product="openEdit"
      @error="(message: string) => (errorMsg = message)"
    />

    <section v-else class="content-panel">
      <div
        v-if="activeTab === 'draft' && canWrite && store.importBatches.length > 0"
        class="import-batch-strip"
        data-field="import-batch-strip"
      >
        <div class="import-batch-strip-title">待提审的导入批次</div>
        <div class="import-batch-list">
          <div
            v-for="batch in store.importBatches"
            :key="batch.id"
            class="import-batch-chip"
            :class="{ active: importBatchFilter === batch.id }"
          >
            <span class="code-text">{{ batch.batch_no }}</span>
            <span class="import-batch-file" :title="batch.source_filename">{{ batch.source_filename }}</span>
            <span class="import-batch-count">{{ batch.draft_count }} 款待提审</span>
            <el-button link type="primary" size="small" data-action="view-import-batch" @click="viewImportBatchDrafts(batch)">
              查看
            </el-button>
            <el-button
              link
              type="primary"
              size="small"
              :loading="submittingApproval"
              data-action="submit-import-batch"
              @click="submitImportBatch(batch)"
            >
              整批提交审核
            </el-button>
          </div>
        </div>
      </div>
      <div class="product-view-bar">
        <div class="product-view-summary">
          <el-checkbox
            v-if="canWrite && viewMode === 'grid' && pagedProducts.length > 0"
            :model-value="allPagedSelected"
            :indeterminate="somePagedSelected"
            data-action="grid-select-all"
            @update:model-value="(checked: unknown) => toggleAllPagedSelection(Boolean(checked))"
          >
            全选本页
          </el-checkbox>
          <span v-if="canWrite && productSelection.length > 0" class="product-selection-count">
            已选 {{ productSelection.length }} 项
          </span>
          <span v-if="filteredProducts.length > 0" class="product-total-count">
            共 {{ filteredProducts.length }} 件产品
          </span>
          <el-button
            v-if="activeTab === 'draft' && canWrite"
            type="primary"
            size="small"
            :disabled="draftSelection.length === 0"
            :loading="submittingApproval"
            data-action="submit-drafts"
            @click="submitDraftSelection"
          >
            提交审核{{ draftSelection.length ? `（${draftSelection.length}）` : "" }}
          </el-button>
        </div>
        <el-segmented v-model="viewMode" class="product-view-switch" data-field="view-mode" :options="viewModeOptions" />
      </div>
      <div
        v-if="viewMode === 'grid'"
        v-loading="store.productsLoading"
        class="product-grid-wrap"
        data-view="grid"
      >
        <div v-if="pagedProducts.length > 0" class="product-grid">
          <article
            v-for="product in pagedProducts"
            :key="product.id"
            class="product-card"
            :class="{
              'is-selected': selectedProductIds.has(product.id),
              'is-expired': product.is_expired,
            }"
            role="button"
            tabindex="0"
            :aria-label="`查看${product.name}详情`"
            @click="openDetail(product)"
            @keydown.enter.self="openDetail(product)"
            @keydown.space.self.prevent="openDetail(product)"
          >
            <div class="product-card-media">
              <el-image v-if="product.image_url" class="product-card-image" :src="product.image_url" :alt="product.name" fit="contain" lazy>
                <template #placeholder>
                  <div class="product-image-placeholder" role="img" aria-label="产品图片加载中">
                    <el-icon><Picture /></el-icon>
                  </div>
                </template>
                <template #error>
                  <div class="product-image-placeholder" role="img" aria-label="默认产品图片">
                    <el-icon><Picture /></el-icon>
                  </div>
                </template>
              </el-image>
              <div v-else class="product-card-image">
                <div class="product-image-placeholder" role="img" aria-label="默认产品图片">
                  <el-icon><Picture /></el-icon>
                </div>
              </div>
              <span v-if="canWrite" class="product-card-check" @click.stop @keydown.stop>
                <el-checkbox
                  :model-value="selectedProductIds.has(product.id)"
                  :aria-label="`选择${product.name}`"
                  @update:model-value="(checked: unknown) => toggleProductSelection(product, Boolean(checked))"
                />
              </span>
              <div
                v-if="!product.category_id || product.is_expired || product.status !== 'active' || product.approval_status === 'draft'"
                class="product-card-badges"
              >
                <el-tag
                  v-if="product.is_expired"
                  class="product-card-expired"
                  type="danger"
                  size="small"
                >
                  已过期
                </el-tag>
                <el-tag
                  v-if="!product.category_id"
                  class="product-card-uncategorized"
                  type="warning"
                  size="small"
                >
                  未分类
                </el-tag>
                <el-tag
                  v-if="product.status !== 'active'"
                  class="product-card-status"
                  type="info"
                  size="small"
                >
                  {{ product.approval_status === "draft" ? "草稿" : "已下架" }}
                </el-tag>
              </div>
              <button
                v-if="product.image_url"
                type="button"
                class="product-card-preview"
                data-action="preview-image"
                :aria-label="`预览${product.name}大图`"
                title="查看大图"
                @click.stop="openImagePreview(product.image_url)"
                @keydown.stop
              >
                <el-icon><ZoomIn /></el-icon>
              </button>
            </div>
            <div class="product-card-body">
              <div class="product-card-name" :title="product.name">{{ product.name }}</div>
              <div class="product-card-meta" :title="productCardMeta(product)">{{ productCardMeta(product) }}</div>
              <div class="product-card-footer">
                <span
                  class="product-card-price"
                  :class="{ 'is-empty': !product.price }"
                  :title="product.price || ''"
                >
                  {{ product.price || "暂无价格" }}
                </span>
                <span v-if="canEditProduct(product)" @click.stop @keydown.stop>
                  <el-dropdown trigger="click" @command="(command: string) => onProductCardCommand(product, command)">
                    <el-button class="product-card-more" link :icon="MoreFilled" :aria-label="`${product.name}更多操作`" />
                    <template #dropdown>
                      <el-dropdown-menu>
                        <el-dropdown-item command="edit">编辑</el-dropdown-item>
                        <el-dropdown-item command="delete" class="product-card-delete">删除</el-dropdown-item>
                      </el-dropdown-menu>
                    </template>
                  </el-dropdown>
                </span>
              </div>
            </div>
          </article>
        </div>
        <el-empty v-else-if="!store.productsLoading" description="暂无产品" />
      </div>
      <el-table
        v-else
        :data="pagedProducts"
        v-loading="store.productsLoading"
        class="data-table"
        empty-text="暂无产品"
        row-key="id"
        style="width: 100%"
        @selection-change="onProductSelectionChange"
      >
        <el-table-column v-if="canWrite" type="selection" width="40" />
        <el-table-column label="产品编号" width="170">
          <template #default="{ row }"><span class="code-text">{{ row.code }}</span></template>
        </el-table-column>
        <el-table-column prop="name" label="产品名称" min-width="210" />
        <el-table-column label="产品图片" width="90">
          <template #default="{ row }">
            <el-image v-if="row.image_url" class="product-thumbnail" :src="row.image_url" :alt="row.name" fit="contain">
              <template #placeholder>
                <div class="product-image-placeholder" role="img" aria-label="产品图片加载中">
                  <el-icon><Picture /></el-icon>
                </div>
              </template>
              <template #error>
                <div class="product-image-placeholder" role="img" aria-label="默认产品图片">
                  <el-icon><Picture /></el-icon>
                </div>
              </template>
            </el-image>
            <div v-else class="product-thumbnail">
              <div class="product-image-placeholder" role="img" aria-label="默认产品图片">
                <el-icon><Picture /></el-icon>
              </div>
            </div>
          </template>
        </el-table-column>
        <el-table-column label="型号" min-width="140" show-overflow-tooltip>
          <template #default="{ row }">{{ row.model || "-" }}</template>
        </el-table-column>
        <el-table-column label="规格" min-width="180" show-overflow-tooltip>
          <template #default="{ row }">{{ getProductSpec(row) }}</template>
        </el-table-column>
        <el-table-column label="类目" min-width="180">
          <template #default="{ row }">{{ categoryPathLabel(row.category_id) }}</template>
        </el-table-column>
        <el-table-column label="品牌" min-width="130">
          <template #default="{ row }">{{ getBrandName(row.brand_id) }}</template>
        </el-table-column>
        <el-table-column label="价格" width="140">
          <template #default="{ row }">{{ row.price || "—" }}</template>
        </el-table-column>
        <el-table-column label="有效期" width="120">
          <template #default="{ row }">
            <span :class="{ 'expired-text': row.is_expired }">{{ row.valid_until || "长期有效" }}</span>
          </template>
        </el-table-column>
        <el-table-column label="标签" min-width="210">
          <template #default="{ row }">
            <div class="tag-cell">
              <el-tag v-for="tag in row.tags" :key="tag.id" size="small">{{ tag.name }}</el-tag>
              <span v-if="row.tags.length === 0">—</span>
            </div>
          </template>
        </el-table-column>
        <el-table-column label="状态" width="100">
          <template #default="{ row }">
            <el-tag
              :type="row.is_expired ? 'danger' : row.status === 'active' ? 'success' : 'info'"
              size="small"
            >
              {{ row.is_expired ? "已过期" : row.status === "active" ? "已上架" : row.approval_status === "draft" ? "草稿" : "已下架" }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="创建时间" width="170">
          <template #default="{ row }">{{ formatTime(row.created_at) }}</template>
        </el-table-column>
        <el-table-column label="更新时间" width="170">
          <template #default="{ row }">{{ formatTime(row.updated_at) }}</template>
        </el-table-column>
        <el-table-column label="操作" :width="canWrite ? 190 : 90" fixed="right">
          <template #default="{ row }">
            <el-button link type="primary" size="small" @click="openDetail(row)">详情</el-button>
            <el-button v-if="canEditProduct(row)" link type="primary" size="small" data-action="edit" @click="openEdit(row)">编辑</el-button>
            <el-button v-if="canEditProduct(row)" link type="danger" size="small" data-action="delete" @click="removeProduct(row)">删除</el-button>
          </template>
        </el-table-column>
      </el-table>
      <div v-if="filteredProducts.length > 0" class="product-pagination">
        <el-pagination
          v-model:current-page="currentPage"
          v-model:page-size="pageSize"
          :page-sizes="[10, 20, 50, 100]"
          :total="filteredProducts.length"
          background
          layout="total, sizes, prev, pager, next"
          size="small"
        />
      </div>
    </section>

    <el-dialog
      v-model="dialogVisible"
      :title="dialogIsEdit ? '编辑产品' : '新建产品'"
      width="620px"
      :close-on-press-escape="false"
    >
      <el-form label-position="top">
        <el-form-item label="产品名称">
          <el-input v-model="dialogName" data-field="product-name" />
        </el-form-item>
        <el-form-item label="型号（选填）">
          <el-input v-model="dialogModel" data-field="product-model" maxlength="128" placeholder="如：CDT18205AS-M" />
        </el-form-item>
        <div class="form-grid">
          <el-form-item label="一级类目">
            <el-select
              :model-value="dialogPrimaryCategoryId"
              data-field="product-primary-category"
              placeholder="请先选择一级类目"
              style="width: 100%"
              @update:model-value="selectDialogPrimaryCategory"
            >
              <el-option v-for="category in store.categoryTree" :key="category.id" :label="category.name" :value="category.id" />
            </el-select>
          </el-form-item>
          <el-form-item label="二级类目">
            <el-select
              v-model="dialogCategoryId"
              data-field="product-secondary-category"
              :disabled="!dialogPrimaryCategoryId"
              placeholder="请选择二级类目"
              style="width: 100%"
            >
              <el-option v-for="category in dialogSecondaryCategories" :key="category.id" :label="category.name" :value="category.id" />
            </el-select>
          </el-form-item>
        </div>
        <el-form-item :label="ownsCatalog ? '品牌' : '品牌（选填）'">
          <el-select
            v-model="dialogBrandId"
            clearable
            data-field="product-brand"
            placeholder="不选择品牌"
            style="width: 100%"
          >
            <el-option v-for="brand in store.brands" :key="brand.id" :label="brand.name" :value="brand.id" />
          </el-select>
        </el-form-item>
        <div class="form-grid">
          <el-form-item v-if="!dialogIsEdit" :label="ownsCatalog ? '价格（元）' : '价格（元，选填）'">
            <el-input
              v-model="dialogPrice"
              data-field="product-price"
              min="0"
              placeholder="如：128.00"
              step="0.01"
              type="number"
            />
          </el-form-item>
          <el-form-item :label="ownsCatalog ? '有效期' : '有效期（选填）'">
            <el-date-picker
              v-model="dialogValidUntil"
              type="date"
              value-format="YYYY-MM-DD"
              :clearable="!ownsCatalog"
              :disabled-date="disablePastDate"
              data-field="product-valid-until"
              placeholder="请选择有效期日期"
              style="width: 100%"
            />
          </el-form-item>
        </div>
        <el-form-item label="产品标签">
          <div class="tag-selector">
            <div v-for="group in activeTagGroups" :key="group.id" class="tag-selector-group">
              <strong>{{ group.name }}</strong>
              <el-checkbox-group v-model="dialogTagIds">
                <el-checkbox v-for="tag in group.tags.filter((item) => item.status === 'active')" :key="tag.id" :value="tag.id">
                  {{ tag.name }}
                </el-checkbox>
              </el-checkbox-group>
            </div>
            <span v-if="activeTagGroups.length === 0">请先在标签管理中创建可用标签</span>
          </div>
        </el-form-item>
        <div class="form-grid">
          <el-form-item label="是否交付标准">
            <el-select
              v-model="dialogIsDeliveryStandard"
              clearable
              :value-on-clear="null"
              placeholder="未设置"
              style="width: 100%"
            >
              <el-option label="是" :value="true" />
              <el-option label="否" :value="false" />
            </el-select>
          </el-form-item>
          <el-form-item label="是否集采">
            <el-select
              v-model="dialogIsCentralized"
              clearable
              :value-on-clear="null"
              placeholder="未设置"
              style="width: 100%"
            >
              <el-option label="是" :value="true" />
              <el-option label="否" :value="false" />
            </el-select>
          </el-form-item>
        </div>
        <el-form-item label="描述（选填)">
          <el-input v-model="dialogDescription" type="textarea" :rows="3" />
        </el-form-item>
        <el-form-item label="备注（选填)">
          <el-input v-model="dialogRemark" type="textarea" :rows="2" />
        </el-form-item>
        <section v-if="!dialogIsEdit" class="initial-sku-section" data-section="initial-sku">
          <div>
            <h4>首个 SKU</h4>
            <p>产品与首个 SKU 将同时创建，Code 均由系统自动生成。</p>
          </div>
          <el-form-item label="SKU 名称">
            <el-input
              v-model="dialogSkuName"
              data-field="initial-sku-name"
              @input="dialogSkuNameCustomized = true"
            />
          </el-form-item>
          <div class="form-grid">
            <el-form-item label="规格（选填）">
              <el-input v-model="dialogSkuSpec" placeholder="如：哑光黑 / 300mm" />
            </el-form-item>
            <el-form-item label="单位">
              <el-select
                v-model="dialogSkuUnit"
                allow-create
                data-field="initial-sku-unit"
                filterable
                placeholder="请选择或输入单位"
                style="width: 100%"
              >
                <el-option label="件" value="piece" />
                <el-option label="套" value="set" />
                <el-option label="米" value="m" />
                <el-option label="平方米" value="m2" />
                <el-option label="箱" value="box" />
              </el-select>
            </el-form-item>
          </div>
        </section>
        <el-form-item v-if="dialogIsEdit && dialogStatusEditable" label="上架状态">
          <el-radio-group v-model="dialogStatus">
            <el-radio-button value="active">上架</el-radio-button>
            <el-radio-button value="discontinued">下架</el-radio-button>
          </el-radio-group>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="dialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="submitting" @click="submitProduct">保存</el-button>
      </template>
    </el-dialog>

    <el-dialog
      v-model="deleteDialogVisible"
      title="删除产品"
      width="760px"
      :close-on-click-modal="false"
      @closed="resetDeleteDialog"
    >
      <template v-if="deleteProductTarget">
        <el-alert
          title="删除产品时，产品下的 SKU 也会一并删除。"
          type="warning"
          :closable="false"
          show-icon
        />
        <p class="delete-confirm-copy">
          确定删除产品「{{ deleteProductTarget.name }}」吗？以下 SKU 将一并删除：
        </p>
        <div v-if="deleteSkusLoading" class="delete-sku-loading" v-loading="deleteSkusLoading">
          正在加载 SKU 信息…
        </div>
        <el-alert
          v-else-if="deleteSkusError"
          :title="deleteSkusError"
          type="error"
          :closable="false"
          show-icon
        />
        <el-table
          v-else-if="deleteProductSkus.length > 0"
          :data="deleteProductSkus"
          class="delete-sku-table"
          row-key="id"
        >
          <el-table-column prop="name" label="SKU 名称" min-width="190" />
          <el-table-column label="SKU Code" min-width="170">
            <template #default="{ row }"><span class="code-text">{{ row.code }}</span></template>
          </el-table-column>
          <el-table-column prop="spec" label="规格" min-width="150">
            <template #default="{ row }">{{ row.spec || "—" }}</template>
          </el-table-column>
          <el-table-column prop="unit" label="单位" width="90" />
          <el-table-column label="状态" width="90">
            <template #default="{ row }">{{ skuStatusLabel(row.status) }}</template>
          </el-table-column>
        </el-table>
        <el-empty v-else description="该产品暂无 SKU" />
      </template>
      <template #footer>
        <el-button @click="deleteDialogVisible = false">取消</el-button>
        <el-button
          type="danger"
          :loading="deleteSubmitting"
          :disabled="deleteSkusLoading || Boolean(deleteSkusError)"
          @click="confirmDeleteProduct"
        >
          确认删除
        </el-button>
      </template>
    </el-dialog>

    <el-dialog
      v-model="importDialogVisible"
      title="导入产品"
      width="min(1280px, 94vw)"
      :close-on-click-modal="false"
      :close-on-press-escape="false"
    >
      <el-alert
        v-if="importError"
        :title="importError"
        type="error"
        show-icon
        class="form-error"
        @close="importError = ''"
      />

      <div v-if="importStep === 'upload'" class="import-upload-step">
        <el-upload
          drag
          :auto-upload="false"
          :show-file-list="false"
          accept=".xls,.xlsx,.zip"
          :on-change="onImportFileChange"
        >
          <div class="import-dropzone">
            <p v-if="importFileName" class="import-file-name">{{ importFileName }}</p>
            <p v-else>拖拽压缩包或 Excel 文件到此处，或点击选择文件</p>
            <p class="muted">支持 .zip（含表格及 images/ 目录）或纯 .xls / .xlsx 表格</p>
          </div>
        </el-upload>
        <div class="import-template-bar">
          <span class="import-template-tip">填写前建议先下载标准模版，按列与图片目录规范整理：</span>
          <el-button
            type="primary"
            link
            :icon="Download"
            :loading="downloadingTemplate"
            @click="handleDownloadTemplate"
          >
            下载产品导入模版 (.zip)
          </el-button>
        </div>
        <p class="muted import-hint">
          模板列：编号、名称、型号、规格、品牌/供应商、价格（元）、有效期、使用部位、产品图片、是否交付标准、是否集采、备注；
          支持在 images/ 目录下放置主图并自动匹配。供应商上传产品时须填写价格和有效期（过了有效期日期即为过期产品，不能再使用）。
          导入后产品类目为空，请在列表中批量维护。
        </p>
      </div>

      <template v-if="importStep === 'preview'">
        <el-alert
          type="info"
          :closable="false"
          show-icon
          :title="`已解析 ${importRows.length} 条物料行${importSkipped.length ? `，跳过 ${importSkipped.length} 行非物料行` : ''}。${ownsCatalog ? '供应商上传须填写价格和有效期。' : ''}导入后类目为空，可在产品列表中批量维护。`"
        />
        <div class="import-batch-bar">
          <span class="muted import-ready-count">
            {{ importReadyCount }} / {{ importRows.length }} 行可导入（{{ ownsCatalog ? "需有名称、价格和有效日期" : "需有名称且格式有效" }}）
          </span>
        </div>
        <el-table
          :data="importRows"
          class="import-table"
          height="480"
          row-key="row_no"
        >
          <el-table-column prop="row_no" label="行号" width="64" />
          <el-table-column label="图片" width="70" align="center">
            <template #default="{ row }">
              <el-image
                v-if="row.image_preview_url"
                :src="row.image_preview_url"
                :preview-src-list="[row.image_preview_url]"
                preview-teleported
                fit="cover"
                class="import-preview-thumb"
              />
              <span v-else class="muted">—</span>
            </template>
          </el-table-column>
          <el-table-column label="编号" width="90">
            <template #default="{ row }">{{ row.source_code || "—" }}</template>
          </el-table-column>
          <el-table-column label="分组" width="110" show-overflow-tooltip>
            <template #default="{ row }">{{ row.section || "—" }}</template>
          </el-table-column>
          <el-table-column label="名称" min-width="150">
            <template #default="{ row }">
              <el-input v-model="row.name" size="small" placeholder="必填" />
            </template>
          </el-table-column>
          <el-table-column label="价格（元）" width="120">
            <template #default="{ row }">
              <el-input
                v-model="row.price"
                data-field="import-row-price"
                size="small"
                :placeholder="ownsCatalog ? '必填' : '选填'"
              />
            </template>
          </el-table-column>
          <el-table-column label="有效期" width="160">
            <template #default="{ row }">
              <el-date-picker
                v-model="row.valid_until"
                type="date"
                value-format="YYYY-MM-DD"
                size="small"
                :clearable="!ownsCatalog"
                :disabled-date="disablePastDate"
                data-field="import-row-valid-until"
                :placeholder="row.invalid_valid_until_raw ? `原值无效：${row.invalid_valid_until_raw}` : ownsCatalog ? '选择日期' : '可选'"
                style="width: 100%"
                @update:model-value="row.invalid_valid_until_raw = null"
              />
            </template>
          </el-table-column>
          <el-table-column label="使用部位" width="110" show-overflow-tooltip>
            <template #default="{ row }">{{ row.usage || "—" }}</template>
          </el-table-column>
          <el-table-column label="品牌" width="110" show-overflow-tooltip>
            <template #default="{ row }">{{ row.brand_name || "—" }}</template>
          </el-table-column>
          <el-table-column label="型号（规格）及颜色" min-width="150" show-overflow-tooltip>
            <template #default="{ row }">{{ row.spec || "—" }}</template>
          </el-table-column>
          <el-table-column label="交付/集采" width="90">
            <template #default="{ row }">
              {{ row.is_delivery_standard === null ? "—" : row.is_delivery_standard ? "是" : "否" }}
              / {{ row.is_centralized === null ? "—" : row.is_centralized ? "是" : "否" }}
            </template>
          </el-table-column>
          <el-table-column label="单位" width="100">
            <template #default="{ row }">
              <el-select v-model="row.unit" size="small" allow-create filterable>
                <el-option
                  v-for="option in importUnitOptions"
                  :key="option.value"
                  :label="option.label"
                  :value="option.value"
                />
              </el-select>
            </template>
          </el-table-column>
          <el-table-column label="问题" min-width="130">
            <template #default="{ row }">
              <span class="import-error-text">{{ importRowValidationError(row) }}</span>
            </template>
          </el-table-column>
        </el-table>
        <p v-if="importSkipped.length" class="muted import-hint">
          已跳过行号：{{ importSkipped.map((row) => row.row_no).join("、") }}
        </p>
      </template>

      <template v-if="importStep === 'result' && importResult">
        <el-alert
          :type="importResult.failed ? 'warning' : 'success'"
          :closable="false"
          show-icon
          :title="`导入完成：成功 ${importResult.created} 条，失败 ${importResult.failed} 条（共 ${importResult.total} 条）`"
        />
        <p v-if="importResult.import_batch_no" class="import-batch-hint" data-field="import-batch-no">
          导入产品已存为草稿，归入导入批次 <span class="code-text">{{ importResult.import_batch_no }}</span>，提交审核通过后才会上架。
        </p>
        <el-table
          v-if="failedImportRows.length"
          :data="failedImportRows"
          class="import-table"
          height="300"
          row-key="row_no"
        >
          <el-table-column prop="row_no" label="行号" width="70" />
          <el-table-column label="名称" min-width="160">
            <template #default="{ row }">{{ importRowName(row.row_no) || "—" }}</template>
          </el-table-column>
          <el-table-column prop="error" label="失败原因" min-width="240" />
        </el-table>
      </template>

      <template #footer>
        <div class="import-dialog-footer">
          <div class="footer-left">
            <el-button
              v-if="importStep === 'upload'"
              type="primary"
              link
              :icon="Download"
              :loading="downloadingTemplate"
              @click="handleDownloadTemplate"
            >
              下载导入模版
            </el-button>
          </div>
          <div class="footer-right">
            <el-button v-if="importStep !== 'result'" @click="importDialogVisible = false">
              取消
            </el-button>
            <el-button
              v-if="importStep === 'upload'"
              type="primary"
              :loading="importParsing"
              :disabled="!importFile"
              @click="parseImportFile"
            >
              解析文件
            </el-button>
            <el-button v-if="importStep === 'preview'" @click="importStep = 'upload'">
              上一步
            </el-button>
            <el-button
              v-if="importStep === 'preview'"
              type="primary"
              :loading="importSubmitting"
              :disabled="!importRows.length || importReadyCount === 0"
              @click="submitImport"
            >
              确认导入（{{ importReadyCount }}）
            </el-button>
            <el-button
              v-if="importStep === 'result' && importResult?.import_batch_id"
              data-action="go-import-drafts"
              @click="goToImportedDrafts"
            >
              去草稿提交审核
            </el-button>
            <el-button v-if="importStep === 'result'" type="primary" @click="importDialogVisible = false">
              完成
            </el-button>
          </div>
        </div>
      </template>
    </el-dialog>

    <el-dialog
      v-model="batchImageDialogVisible"
      title="批量上传产品图片"
      width="min(860px, 94vw)"
      :close-on-click-modal="false"
    >
      <el-alert
        v-if="batchImageError"
        :title="batchImageError"
        type="error"
        show-icon
        class="form-error"
        @close="batchImageError = ''"
      />

      <div v-if="batchImageStep === 'upload'" class="import-upload-step">
        <el-upload
          drag
          :auto-upload="false"
          :show-file-list="false"
          accept=".zip"
          :on-change="onBatchImageFileChange"
        >
          <div class="import-dropzone">
            <p v-if="batchImageFileName" class="import-file-name">{{ batchImageFileName }}</p>
            <p v-else>拖拽包含图片的 .zip 压缩包到此处，或点击选择文件</p>
            <p class="muted">仅支持 .zip 压缩包（内含 .png / .jpg / .jpeg / .webp 格式图片）</p>
          </div>
        </el-upload>
        <p class="muted import-hint">
          系统将自动按图片文件名在当前产品库中匹配已有产品并更新主图。命名规则如下（满足其一即可）：
          <br />• <strong>产品名称</strong>：如 <code>雅士白大理石.png</code>
          <br />• <strong>产品型号</strong>：如 <code>YSB-800.jpg</code>
          <br />• <strong>系统编号</strong>：如 <code>PROD-0A1B2C.png</code>
        </p>
      </div>

      <template v-if="batchImageStep === 'result' && batchImageResult">
        <el-alert
          :type="batchImageResult.unmatched_count ? 'warning' : 'success'"
          :closable="false"
          show-icon
          :title="`图片批量更新完成：成功关联 ${batchImageResult.matched_count} 张，未匹配 ${batchImageResult.unmatched_count} 张（共 ${batchImageResult.total_images} 张图片）`"
        />

        <div v-if="batchImageResult.unmatched?.length" style="margin-top: 16px">
          <p class="muted" style="margin-bottom: 8px"><strong>未匹配图片列表：</strong></p>
          <el-table
            :data="batchImageResult.unmatched || []"
            class="import-table"
            height="200"
            row-key="filename"
          >
            <el-table-column prop="filename" label="图片文件名" min-width="200" />
            <el-table-column prop="reason" label="未匹配原因" min-width="240" />
          </el-table>
        </div>

        <div v-if="batchImageResult.matched?.length" style="margin-top: 16px">
          <p class="muted" style="margin-bottom: 8px"><strong>已关联产品明细：</strong></p>
          <el-table
            :data="batchImageResult.matched || []"
            class="import-table"
            height="200"
            row-key="filename"
          >
            <el-table-column prop="filename" label="图片文件名" min-width="180" />
            <el-table-column prop="product_name" label="匹配产品" min-width="180" />
            <el-table-column prop="product_code" label="产品编号" width="160">
              <template #default="{ row }"><span class="code-text">{{ row.product_code }}</span></template>
            </el-table-column>
            <el-table-column prop="status" label="状态" width="100">
              <template #default="{ row }">
                <el-tag :type="row.status === 'updated' ? 'success' : 'danger'" size="small">
                  {{ row.status === 'updated' ? '已更新' : '失败' }}
                </el-tag>
              </template>
            </el-table-column>
          </el-table>
        </div>
      </template>

      <template #footer>
        <div class="import-dialog-footer">
          <div class="footer-left"></div>
          <div class="footer-right">
            <el-button v-if="batchImageStep !== 'result'" @click="batchImageDialogVisible = false">
              取消
            </el-button>
            <el-button
              v-if="batchImageStep === 'upload'"
              type="primary"
              :loading="batchImageUploading"
              :disabled="!batchImageFile"
              @click="submitBatchImages"
            >
              开始上传并匹配
            </el-button>
            <el-button v-if="batchImageStep === 'result'" type="primary" @click="batchImageDialogVisible = false">
              完成
            </el-button>
          </div>
        </div>
      </template>
    </el-dialog>

    <el-dialog
      v-model="batchDialogVisible"
      title="批量设置类目"
      width="520px"
      :close-on-click-modal="false"
    >
      <el-alert
        v-if="batchError"
        :title="batchError"
        type="error"
        show-icon
        class="form-error"
        @close="batchError = ''"
      />
      <p class="muted">
        将为已选的 {{ productSelection.length }} 个产品设置类目：
      </p>
      <el-cascader
        v-model="batchCategoryPath"
        :options="store.categoryTree"
        :props="cascaderProps"
        placeholder="一级类目 / 二级类目"
        clearable
        style="width: 100%"
      />
      <template v-if="batchResult">
        <el-alert
          type="warning"
          :closable="false"
          show-icon
          class="batch-result-alert"
          :title="`已更新 ${batchResult.updated} 条，失败 ${batchResult.failed} 条`"
        />
        <el-table
          v-if="failedBatchRows.length"
          :data="failedBatchRows"
          class="import-table"
          height="220"
          row-key="product_id"
        >
          <el-table-column label="产品" min-width="160">
            <template #default="{ row }">{{ batchProductName(row.product_id) }}</template>
          </el-table-column>
          <el-table-column prop="error" label="失败原因" min-width="200" />
        </el-table>
      </template>
      <template #footer>
        <el-button @click="batchDialogVisible = false">取消</el-button>
        <el-button
          type="primary"
          :loading="batchSubmitting"
          :disabled="batchCategoryPath.length < 2"
          @click="submitBatchCategory"
        >
          确定
        </el-button>
      </template>
    </el-dialog>

    <el-image-viewer
      v-if="previewVisible"
      :url-list="previewImageUrls"
      teleported
      @close="closeImagePreview"
    />
  </div>
</template>

<style scoped>
.import-batch-strip {
  display: flex;
  flex-direction: column;
  gap: 8px;
  padding: 10px 12px;
  margin-bottom: 12px;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-card);
  background: var(--color-bg-subtle);
}
.import-batch-strip-title {
  font-size: var(--font-size-caption);
  font-weight: 600;
  color: var(--color-text-secondary);
}
.import-batch-list {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}
.import-batch-chip {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  padding: 4px 10px;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-button);
  background: var(--color-bg-base);
  font-size: var(--font-size-caption);
}
.import-batch-chip.active {
  border-color: var(--color-primary);
}
.import-batch-file {
  max-width: 200px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  color: var(--color-text-primary);
}
.import-batch-count {
  color: var(--color-text-secondary);
}
.import-batch-hint {
  margin: 10px 0 0;
  font-size: var(--font-size-caption);
  color: var(--color-text-secondary);
}
.product-thumbnail {
  width: calc(var(--spacing-card) * 3);
  height: calc(var(--spacing-card) * 3);
  display: block;
  border-radius: var(--radius-tag);
  background: var(--color-bg-subtle);
}

.product-image-placeholder {
  display: grid;
  place-items: center;
  width: 100%;
  height: 100%;
  color: var(--color-text-muted);
  font-size: calc(var(--font-size-body) * 2);
}

.product-filter-bar {
  flex-wrap: nowrap;
  align-items: center;
}

.filter-controls,
.filter-actions {
  display: flex;
  align-items: center;
  gap: 10px;
}

.filter-controls {
  flex: 1 1 auto;
  min-width: min-content;
}

.filter-controls > :deep(.el-select) {
  flex: 1 1 0;
  width: auto;
  min-width: 96px;
  max-width: 160px;
}

.keyword-input {
  flex: 1.4 1 200px;
  width: auto;
  min-width: 168px;
  max-width: 260px;
}

.filter-actions {
  flex: none;
  margin-left: auto;
}

.filter-actions :deep(.el-button) {
  margin-left: 0;
}

.product-view-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: var(--spacing-card);
}

.product-view-summary {
  display: flex;
  align-items: center;
  gap: 12px;
  min-height: 24px;
}

.product-selection-count {
  color: var(--color-primary);
  font-size: var(--font-size-caption);
  font-weight: var(--font-weight-title);
}

.product-total-count {
  color: var(--color-text-muted);
  font-size: var(--font-size-caption);
}

.product-view-switch {
  margin-left: auto;
}

.product-grid-wrap {
  min-height: 200px;
}

.product-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(212px, 1fr));
  gap: 14px;
}

.product-card {
  display: flex;
  flex-direction: column;
  min-width: 0;
  overflow: hidden;
  background: var(--color-bg-base);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-card);
  cursor: pointer;
  transition: border-color 0.2s, box-shadow 0.2s;
}

.product-card:hover,
.product-card:focus-visible,
.product-card.is-selected {
  border-color: var(--color-primary);
  box-shadow: 0 6px 18px rgb(15 23 42 / 8%);
  outline: none;
}

.product-card-media {
  position: relative;
  background: var(--color-bg-subtle);
  border-bottom: 1px solid var(--color-border);
}

.product-card-image {
  display: block;
  width: 100%;
  aspect-ratio: 4 / 3;
}

.product-card-check {
  position: absolute;
  top: 8px;
  left: 8px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  padding: 4px;
  background: rgb(255 255 255 / 92%);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-tag);
  box-shadow: 0 1px 3px rgb(15 23 42 / 10%);
}

.product-card-check :deep(.el-checkbox) {
  height: auto;
}

.product-card-badges {
  position: absolute;
  top: 8px;
  right: 8px;
  display: flex;
  flex-wrap: wrap;
  justify-content: flex-end;
  gap: 4px;
  max-width: calc(100% - 56px);
}

.product-card-preview {
  position: absolute;
  right: 8px;
  bottom: 8px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 28px;
  height: 28px;
  padding: 0;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-tag);
  background: rgb(255 255 255 / 92%);
  color: var(--color-text-primary);
  font-size: var(--font-size-title);
  cursor: pointer;
  opacity: 0.85;
  box-shadow: 0 1px 3px rgb(15 23 42 / 10%);
  transition: opacity 0.15s, color 0.15s, border-color 0.15s;
}

.product-card:hover .product-card-preview,
.product-card-preview:hover,
.product-card-preview:focus-visible {
  opacity: 1;
  color: var(--color-primary);
  border-color: var(--color-primary);
  outline: none;
}

.product-card-body {
  display: flex;
  flex: 1;
  flex-direction: column;
  gap: 6px;
  padding: 10px 12px 8px;
}

.product-card-name {
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
  color: var(--color-text-heading);
  font-size: var(--font-size-body);
  font-weight: var(--font-weight-title);
  line-height: 1.4;
  word-break: break-word;
}

.product-card-meta {
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
  color: var(--color-text-secondary);
  font-size: var(--font-size-caption);
  line-height: 1.45;
  word-break: break-word;
}

.product-card-footer {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 6px;
  min-height: 24px;
  margin-top: auto;
  padding-top: 6px;
  border-top: 1px solid var(--color-bg-subtle);
}

.product-card-price {
  overflow: hidden;
  color: var(--color-danger);
  font-size: var(--font-size-title);
  font-weight: var(--font-weight-title);
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
  text-overflow: ellipsis;
}

.product-card-price.is-empty {
  color: var(--color-text-muted);
  font-size: var(--font-size-caption);
  font-weight: var(--font-weight-body);
}

.product-card.is-expired {
  border-color: var(--color-border-strong);
}

.product-card.is-expired .product-card-media {
  opacity: 0.72;
}

.expired-text {
  color: var(--color-danger);
  font-weight: var(--font-weight-title);
}

.product-card-more {
  flex: none;
  color: var(--color-text-secondary);
}

:global(.product-card-delete.el-dropdown-menu__item) {
  color: var(--color-danger);
}

.product-pagination {
  display: flex;
  justify-content: flex-end;
  margin-top: var(--spacing-card);
}

.delete-confirm-copy {
  margin: 16px 0;
  color: var(--color-text-regular);
}

.delete-sku-table {
  margin-top: 12px;
}

.delete-sku-loading {
  min-height: 96px;
  padding: 24px;
  color: var(--color-text-muted);
  text-align: center;
}

.import-upload-step {
  display: grid;
  gap: 14px;
}

.import-dropzone {
  display: grid;
  gap: 6px;
  padding: 12px 0;
}

.import-template-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 10px 14px;
  background-color: var(--color-background-soft);
  border-radius: var(--border-radius-sm);
  font-size: var(--font-size-caption);
  color: var(--color-text-secondary);
}

.import-template-tip {
  color: var(--color-text-regular);
}

.import-dialog-footer {
  display: flex;
  align-items: center;
  justify-content: space-between;
  width: 100%;
}

.import-dialog-footer .footer-right {
  display: flex;
  align-items: center;
  gap: 12px;
}

.import-dropzone p {
  margin: 0;
}

.import-file-name {
  color: var(--color-text-heading);
  font-weight: 600;
}

.batch-result-alert {
  margin: 12px 0;
}

.import-hint {
  margin: 0;
  font-size: var(--font-size-caption);
}

.import-batch-bar {
  display: flex;
  align-items: center;
  gap: 10px;
  margin: 14px 0;
}

.import-ready-count {
  margin-left: auto;
}

.import-table {
  margin-top: 4px;
}

.import-preview-thumb {
  width: 36px;
  height: 36px;
  border-radius: var(--border-radius-sm);
  display: block;
  margin: 0 auto;
}

.import-error-text {
  color: var(--color-danger);
  font-size: var(--font-size-caption);
}

.tag-cell {
  display: flex;
  flex-wrap: wrap;
  gap: 5px;
}

.form-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 14px;
}

.tag-selector {
  display: grid;
  gap: 12px;
  width: 100%;
  padding: 12px;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-button);
}

.tag-selector-group {
  display: grid;
  grid-template-columns: 90px 1fr;
  gap: 12px;
}

.initial-sku-section {
  display: grid;
  gap: 12px;
  margin-top: 18px;
  padding: 16px;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-button);
  background: var(--color-surface-muted);
}

.initial-sku-section h4,
.initial-sku-section p {
  margin: 0;
}

.initial-sku-section p {
  margin-top: 4px;
  color: var(--color-text-muted);
  font-size: var(--font-size-caption);
}

@media (max-width: 720px) {
  .form-grid {
    grid-template-columns: 1fr;
  }
}
</style>
