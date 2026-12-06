<script setup lang="ts">
import { computed, reactive, ref, watch } from "vue";
import { ElMessage, ElMessageBox } from "element-plus";
import { Picture } from "@element-plus/icons-vue";
import { getErrorMessage } from "../../api/client";
import type { ProductItem, ProductUpdateInput } from "../../api/material";
import { formatDateTime } from "../../api/workflow";
import { useMaterialStore } from "../../stores/material";
import { describeSubmitError } from "./approvalErrors";
import { MAX_SUBMIT_PRODUCTS, type DraftBatchRow } from "./draftBatches";

interface InlineDraftRow {
  name: string;
  model: string;
  categoryPath: string[];
  brand_id: string;
  price: string;
  valid_until: string;
  is_delivery_standard: boolean | null;
  is_centralized: boolean | null;
  remark: string;
}

const props = defineProps<{
  batch: DraftBatchRow | null;
  canWrite: boolean;
  ownsCatalog: boolean;
}>();

const emit = defineEmits<{
  (e: "close"): void;
  (e: "changed"): void;
  (e: "open-detail", product: ProductItem): void;
  (e: "edit-product", product: ProductItem): void;
  (e: "delete-product", product: ProductItem): void;
  (e: "batch-category", products: ProductItem[]): void;
  (e: "error", message: string): void;
}>();

const store = useMaterialStore();
const visible = computed({
  get: () => props.batch !== null,
  set: (value: boolean) => {
    if (!value) emit("close");
  },
});
const batchProducts = computed(() => props.batch?.products ?? []);
const keyword = ref("");
const categoryFilter = ref<"" | "uncategorized" | "categorized">("");
const validityFilter = ref<"" | "active" | "expired">("");
const page = ref(1);
const pageSize = ref(20);
const selectedRows = ref<ProductItem[]>([]);
const savingIds = reactive<Record<string, boolean>>({});
const rowErrors = reactive<Record<string, string>>({});
const rowDrafts = reactive<Record<string, InlineDraftRow>>({});
const savingAll = ref(false);
const submitting = ref<"" | "selected" | "all">("");
const cascaderProps = { value: "id", label: "name" };

const categoryParentById = computed(() => {
  const map = new Map<string, string>();
  for (const parent of store.categoryTree) {
    for (const child of parent.children) map.set(child.id, parent.id);
  }
  return map;
});

const categoryLabelById = computed(() => {
  const map = new Map<string, string>();
  for (const parent of store.categoryTree) {
    for (const child of parent.children) map.set(child.id, `${parent.name} / ${child.name}`);
  }
  return map;
});

const brandById = computed(() => new Map(store.brands.map((brand) => [brand.id, brand.name])));
const productById = computed(() => new Map(store.products.map((product) => [product.id, product])));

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

function isPriceEditable(product: ProductItem) {
  const raw = product.price?.trim();
  if (!raw) return true;
  if (raw.includes("~") || raw.includes("/")) return false;
  return /^[¥￥]?\s*\d+(\.\d{1,2})?$/.test(raw);
}

function extractEditablePrice(product: ProductItem) {
  if (!isPriceEditable(product)) return "";
  const raw = product.price?.trim() ?? "";
  return raw.replace(/[¥￥,\s元]/g, "");
}

function categoryPathOf(categoryId: string | null): string[] {
  if (!categoryId) return [];
  const parentId = categoryParentById.value.get(categoryId);
  return parentId ? [parentId, categoryId] : [];
}

function baselineOf(product: ProductItem): InlineDraftRow {
  return {
    name: product.name,
    model: product.model ?? "",
    categoryPath: categoryPathOf(product.category_id),
    brand_id: product.brand_id ?? "",
    price: extractEditablePrice(product),
    valid_until: product.valid_until ?? "",
    is_delivery_standard: product.is_delivery_standard ?? null,
    is_centralized: product.is_centralized ?? null,
    remark: product.remark ?? "",
  };
}

function syncDrafts(products: ProductItem[], resetAll = false) {
  const activeIds = new Set(products.map((product) => product.id));
  for (const id of Object.keys(rowDrafts)) {
    if (resetAll || !activeIds.has(id)) {
      delete rowDrafts[id];
      delete rowErrors[id];
    }
  }
  for (const product of products) {
    if (!rowDrafts[product.id]) {
      rowDrafts[product.id] = baselineOf(product);
    }
  }
}

const EMPTY_DRAFT: InlineDraftRow = {
  name: "",
  model: "",
  categoryPath: [],
  brand_id: "",
  price: "",
  valid_until: "",
  is_delivery_standard: null,
  is_centralized: null,
  remark: "",
};

function draftOf(product: ProductItem): InlineDraftRow {
  if (!product?.id) return EMPTY_DRAFT;
  if (!rowDrafts[product.id]) {
    rowDrafts[product.id] = baselineOf(product);
  }
  return rowDrafts[product.id];
}

watch(
  () => props.batch?.id,
  () => {
    selectedRows.value = [];
    page.value = 1;
    keyword.value = "";
    categoryFilter.value = "";
    validityFilter.value = "";
    syncDrafts(batchProducts.value, true);
  },
  { immediate: true },
);

watch(
  batchProducts,
  (products) => {
    syncDrafts(products, false);
    const visibleIds = new Set(products.map((product) => product.id));
    selectedRows.value = selectedRows.value.filter((item) => visibleIds.has(item.id));
  },
  { immediate: true },
);

// 类目树延迟加载完成后，补全尚未编辑行的类目级联路径
watch(categoryParentById, () => {
  for (const product of batchProducts.value) {
    const draft = rowDrafts[product.id];
    if (draft && draft.categoryPath.length === 0 && product.category_id) {
      draft.categoryPath = categoryPathOf(product.category_id);
    }
  }
});

function buildPatchPayload(product: ProductItem): ProductUpdateInput {
  const draft = draftOf(product);
  const base = baselineOf(product);
  const payload: ProductUpdateInput = {};

  const nextName = draft.name.trim();
  if (nextName !== base.name) payload.name = nextName;

  const nextModel = draft.model.trim() || null;
  if (nextModel !== (base.model.trim() || null)) payload.model = nextModel;

  const nextCategoryId = draft.categoryPath.length >= 2
    ? draft.categoryPath[draft.categoryPath.length - 1]
    : null;
  if (nextCategoryId && nextCategoryId !== product.category_id) {
    payload.category_id = nextCategoryId;
  }

  const nextBrandId = draft.brand_id || null;
  if (nextBrandId !== (base.brand_id || null)) payload.brand_id = nextBrandId;

  if (isPriceEditable(product)) {
    const nextPrice = draft.price.trim().replace(/[¥￥,\s元]/g, "");
    if (nextPrice !== base.price) {
      payload.price = nextPrice || null;
    }
  }

  const nextValidUntil = (draft.valid_until || "").trim() || null;
  if (nextValidUntil !== (base.valid_until || null)) {
    payload.valid_until = nextValidUntil;
  }

  if (draft.is_delivery_standard !== base.is_delivery_standard) {
    payload.is_delivery_standard = draft.is_delivery_standard;
  }
  if (draft.is_centralized !== base.is_centralized) {
    payload.is_centralized = draft.is_centralized;
  }

  const nextRemark = draft.remark.trim() || null;
  if (nextRemark !== (base.remark.trim() || null)) payload.remark = nextRemark;

  return payload;
}

function isRowDirty(product: ProductItem) {
  if (!product?.id) return false;
  return Object.keys(buildPatchPayload(product)).length > 0;
}

const dirtyProducts = computed(() => batchProducts.value.filter((product) => isRowDirty(product)));

function validateRow(product: ProductItem): string {
  const draft = draftOf(product);
  const name = draft.name.trim();
  if (!name) return "产品名称不能为空";
  if (name.length > 128) return "产品名称不能超过 128 字符";
  if (draft.model.trim().length > 128) return "型号不能超过 128 字符";
  if (draft.categoryPath.length === 1) return "请选择二级类目";
  if (props.ownsCatalog && !draft.brand_id) return "供应商必须选择品牌";
  if (isPriceEditable(product)) {
    const cleanedPrice = draft.price.trim().replace(/[¥￥,\s元]/g, "");
    if (props.ownsCatalog && !cleanedPrice) return "供应商必须填写价格";
    if (cleanedPrice && !/^\d+(\.\d{1,2})?$/.test(cleanedPrice)) {
      return "价格必须是大于等于 0 的数字，最多保留两位小数";
    }
  }
  const validity = (draft.valid_until || "").trim();
  if (props.ownsCatalog && !validity) return "供应商必须选择有效期";
  if (validity) {
    if (!isValidIsoDate(validity)) return "有效期格式无效";
    if (validity !== (product.valid_until ?? "") && validity < todayIsoDate()) {
      return "产品有效期不能早于今天";
    }
  }
  if (draft.remark.trim().length > 500) return "备注不能超过 500 字符";
  return "";
}

async function saveRow(product: ProductItem, silent = false): Promise<boolean> {
  const err = validateRow(product);
  if (err) {
    rowErrors[product.id] = err;
    if (!silent) emit("error", `${product.name || "该产品"}：${err}`);
    return false;
  }
  const payload = buildPatchPayload(product);
  if (Object.keys(payload).length === 0) {
    delete rowErrors[product.id];
    return true;
  }
  savingIds[product.id] = true;
  delete rowErrors[product.id];
  try {
    const updated = await store.updateProductInline(product.id, payload);
    rowDrafts[product.id] = baselineOf(updated);
    if (!silent) ElMessage.success("已保存");
    return true;
  } catch (error) {
    const message = getErrorMessage(error, "保存失败");
    rowErrors[product.id] = message;
    if (!silent) emit("error", `${product.name}：${message}`);
    return false;
  } finally {
    savingIds[product.id] = false;
  }
}

function resetRow(product: ProductItem) {
  rowDrafts[product.id] = baselineOf(product);
  delete rowErrors[product.id];
}

async function saveAllDirty() {
  const targets = dirtyProducts.value;
  if (targets.length === 0) return;
  const invalidMessages: string[] = [];
  for (const product of targets) {
    const err = validateRow(product);
    if (err) {
      rowErrors[product.id] = err;
      invalidMessages.push(`${product.name || product.code}（${err}）`);
    } else {
      delete rowErrors[product.id];
    }
  }
  if (invalidMessages.length > 0) {
    emit("error", `保存失败，请先修正：${invalidMessages.join("；")}`);
    return;
  }
  savingAll.value = true;
  let saved = 0;
  let failed = 0;
  try {
    for (const product of targets) {
      const ok = await saveRow(product, true);
      if (ok) saved += 1;
      else failed += 1;
    }
    if (failed === 0) {
      ElMessage.success(`已保存 ${saved} 款产品的修改`);
    } else {
      emit("error", `已保存 ${saved} 款，${failed} 款保存失败，请检查行内错误提示`);
    }
  } finally {
    savingAll.value = false;
  }
}

const filteredProducts = computed(() => {
  const kw = keyword.value.trim().toLocaleLowerCase();
  return batchProducts.value.filter((product) => {
    if (categoryFilter.value === "uncategorized" && product.category_id !== null) return false;
    if (categoryFilter.value === "categorized" && product.category_id === null) return false;
    if (validityFilter.value === "expired" && !product.is_expired) return false;
    if (validityFilter.value === "active" && product.is_expired) return false;
    if (!kw) return true;
    return product.name.toLocaleLowerCase().includes(kw)
      || product.code.toLocaleLowerCase().includes(kw)
      || (product.model ?? "").toLocaleLowerCase().includes(kw);
  });
});

const pagedProducts = computed(() => {
  const start = (page.value - 1) * pageSize.value;
  return filteredProducts.value.slice(start, start + pageSize.value);
});

watch([keyword, categoryFilter, validityFilter, pageSize], () => {
  page.value = 1;
});

watch(
  () => filteredProducts.value.length,
  (total) => {
    const maxPage = Math.max(1, Math.ceil(total / pageSize.value));
    if (page.value > maxPage) page.value = maxPage;
  },
);

function onSelectionChange(rows: ProductItem[]) {
  selectedRows.value = rows;
}

function guardUnsavedBeforeSubmit(): boolean {
  if (dirtyProducts.value.length > 0) {
    emit("error", `当前有 ${dirtyProducts.value.length} 款产品尚未保存修改，请先保存后再提交审核`);
    return false;
  }
  return true;
}

async function submitSelected() {
  if (!guardUnsavedBeforeSubmit()) return;
  const ids = selectedRows.value.map((product) => product.id);
  if (ids.length === 0) return;
  if (ids.length > MAX_SUBMIT_PRODUCTS) {
    emit("error", `单个批次最多提交 ${MAX_SUBMIT_PRODUCTS} 款产品，请分批提交`);
    return;
  }
  try {
    await ElMessageBox.confirm(
      `将选中的 ${ids.length} 款草稿打包为一个批次提交审核，审核期间不可修改。确认提交？`,
      "提交审核",
      { type: "warning", confirmButtonText: "提交审核", cancelButtonText: "取消" },
    );
  } catch {
    return;
  }
  submitting.value = "selected";
  try {
    const created = await store.submitApprovalBatch({ product_ids: ids });
    selectedRows.value = [];
    ElMessage.success(created.status === "approved"
      ? `批次 ${created.batch_no} 已免审通过并上架`
      : `已提交审核，批次号 ${created.batch_no}`);
    emit("changed");
  } catch (error) {
    emit("error", describeSubmitError(error, productById.value));
  } finally {
    submitting.value = "";
  }
}

async function handleBeforeClose(done: () => void) {
  if (dirtyProducts.value.length === 0) {
    done();
    return;
  }
  try {
    await ElMessageBox.confirm(
      `当前有 ${dirtyProducts.value.length} 款产品尚未保存修改，关闭后将放弃未保存的改动。确认关闭？`,
      "放弃未保存修改",
      { type: "warning", confirmButtonText: "放弃并关闭", cancelButtonText: "继续编辑" },
    );
    done();
  } catch {
    // 取消关闭，保留当前编辑
  }
}

function requestClose() {
  void handleBeforeClose(() => {
    visible.value = false;
  });
}

async function submitWholeBatch() {
  if (!guardUnsavedBeforeSubmit()) return;
  const batch = props.batch;
  if (!batch) return;
  if (batch.source_kind === "manual" && batch.products.length > MAX_SUBMIT_PRODUCTS) {
    emit("error", `单个批次最多提交 ${MAX_SUBMIT_PRODUCTS} 款产品，请分批勾选提交`);
    return;
  }
  const confirmText = batch.source_kind === "import"
    ? `将导入批次 ${batch.batch_no} 中 ${batch.draft_count} 款待提审草稿整批提交审核。确认提交？`
    : `将「${batch.title}」中 ${batch.draft_count} 款草稿打包提交审核，审核期间不可修改。确认提交？`;
  try {
    await ElMessageBox.confirm(confirmText, "整批提交审核", {
      type: "warning",
      confirmButtonText: "提交审核",
      cancelButtonText: "取消",
    });
  } catch {
    return;
  }
  submitting.value = "all";
  try {
    const body = batch.source_kind === "import" && batch.batch_no !== "—"
      ? { import_batch_id: batch.id }
      : { product_ids: batch.products.map((product) => product.id) };
    const created = await store.submitApprovalBatch(body);
    selectedRows.value = [];
    ElMessage.success(created.status === "approved"
      ? `批次 ${created.batch_no} 已免审通过并上架`
      : `已提交审核，批次号 ${created.batch_no}`);
    emit("changed");
    emit("close");
  } catch (error) {
    emit("error", describeSubmitError(error, productById.value));
  } finally {
    submitting.value = "";
  }
}

function flagLabel(value: boolean | null) {
  if (value === null) return "未设置";
  return value ? "是" : "否";
}
</script>

<template>
  <el-drawer
    v-model="visible"
    size="min(1280px, 92vw)"
    class="draft-batch-detail-drawer"
    :title="batch ? `草稿批次详情 · ${batch.title}` : '草稿批次详情'"
    :close-on-press-escape="false"
    :before-close="handleBeforeClose"
    destroy-on-close
  >
    <div v-if="batch" class="drawer-body" data-view="draft-batch-products">
      <div class="drawer-meta">
        <span v-if="batch.batch_no !== '—'" class="code-text">{{ batch.batch_no }}</span>
        <span class="status-tag closed">{{ batch.source_kind === "import" ? "模板导入" : "手工新建" }}</span>
        <span class="status-tag pending">草稿</span>
        <span class="meta-text">
          <template v-if="batch.source_kind === 'import'">{{ batch.source_party_name || "运营方自建" }} · </template>
          <template v-if="batch.created_by_name">创建人 {{ batch.created_by_name }} · </template>
          共 {{ batch.draft_count }} 款
          <template v-if="batch.uncategorized_count > 0"> · 未分类 {{ batch.uncategorized_count }} 款</template>
          <template v-if="batch.expired_count > 0"> · 已过期 {{ batch.expired_count }} 款</template>
          <template v-if="batch.created_at"> · 创建于 {{ formatDateTime(batch.created_at) }}</template>
        </span>
      </div>

      <div class="drawer-toolbar">
        <div class="batch-toolbar">
          <el-input
            v-model="keyword"
            clearable
            placeholder="搜索产品名称 / 编号 / 型号"
            style="width: 240px"
          />
          <el-select v-model="categoryFilter" clearable placeholder="类目状态" style="width: 130px">
            <el-option label="未分类" value="uncategorized" />
            <el-option label="已分类" value="categorized" />
          </el-select>
          <el-select v-model="validityFilter" clearable placeholder="有效期" style="width: 130px">
            <el-option label="未过期" value="active" />
            <el-option label="已过期" value="expired" />
          </el-select>
        </div>
        <div v-if="canWrite" class="drawer-toolbar-actions">
          <el-button
            v-if="dirtyProducts.length > 0"
            type="primary"
            plain
            size="small"
            :loading="savingAll"
            data-action="save-all-drafts"
            @click="saveAllDirty"
          >
            保存全部修改（{{ dirtyProducts.length }}）
          </el-button>
          <el-button
            size="small"
            :disabled="selectedRows.length === 0"
            data-action="batch-category-drafts"
            @click="emit('batch-category', selectedRows)"
          >
            批量设置类目{{ selectedRows.length ? `（${selectedRows.length}）` : "" }}
          </el-button>
        </div>
      </div>

    <el-table
      :data="pagedProducts"
      class="data-table draft-inline-table"
      empty-text="暂无草稿产品"
      row-key="id"
      style="width: 100%"
      @selection-change="onSelectionChange"
    >
      <el-table-column v-if="canWrite" type="selection" width="40" />
      <el-table-column label="产品编号" width="150">
        <template #default="{ row }"><span class="code-text">{{ row.code }}</span></template>
      </el-table-column>
      <el-table-column label="图片" width="72" align="center">
        <template #default="{ row }">
          <el-image v-if="row.image_url" class="inline-thumb" :src="row.image_url" :alt="row.name" fit="contain">
            <template #error>
              <div class="inline-thumb-placeholder"><el-icon><Picture /></el-icon></div>
            </template>
          </el-image>
          <div v-else class="inline-thumb">
            <div class="inline-thumb-placeholder"><el-icon><Picture /></el-icon></div>
          </div>
        </template>
      </el-table-column>
      <el-table-column label="产品名称" min-width="190">
        <template #default="{ row }">
          <template v-if="canWrite">
            <el-input
              v-model="draftOf(row).name"
              size="small"
              maxlength="128"
              data-field="inline-name"
              placeholder="必填"
            />
            <div v-if="rowErrors[row.id]" class="inline-row-error">{{ rowErrors[row.id] }}</div>
          </template>
          <span v-else>{{ row.name }}</span>
        </template>
      </el-table-column>
      <el-table-column label="型号" min-width="130">
        <template #default="{ row }">
          <el-input
            v-if="canWrite"
            v-model="draftOf(row).model"
            size="small"
            maxlength="128"
            data-field="inline-model"
            placeholder="选填"
          />
          <span v-else>{{ row.model || "-" }}</span>
        </template>
      </el-table-column>
      <el-table-column label="规格" min-width="130" show-overflow-tooltip>
        <template #default="{ row }">{{ row.specs || "-" }}</template>
      </el-table-column>
      <el-table-column label="类目" min-width="190">
        <template #default="{ row }">
          <el-cascader
            v-if="canWrite"
            v-model="draftOf(row).categoryPath"
            :options="store.categoryTree"
            :props="cascaderProps"
            size="small"
            placeholder="未设置"
            data-field="inline-category"
            style="width: 100%"
          />
          <span v-else>{{ row.category_id ? (categoryLabelById.get(row.category_id) || "—") : "未设置" }}</span>
        </template>
      </el-table-column>
      <el-table-column label="品牌" min-width="140">
        <template #default="{ row }">
          <el-select
            v-if="canWrite"
            v-model="draftOf(row).brand_id"
            size="small"
            :clearable="!ownsCatalog"
            filterable
            placeholder="未设置品牌"
            data-field="inline-brand"
            style="width: 100%"
          >
            <el-option v-for="brand in store.brands" :key="brand.id" :label="brand.name" :value="brand.id" />
          </el-select>
          <span v-else>{{ row.brand_id ? (brandById.get(row.brand_id) || "—") : "未设置品牌" }}</span>
        </template>
      </el-table-column>
      <el-table-column label="价格（元）" width="125">
        <template #default="{ row }">
          <el-input
            v-if="canWrite && isPriceEditable(row)"
            v-model="draftOf(row).price"
            size="small"
            data-field="inline-price"
            :placeholder="ownsCatalog ? '必填' : '选填'"
          />
          <span v-else>{{ row.price || "—" }}</span>
        </template>
      </el-table-column>
      <el-table-column label="有效期" width="155">
        <template #default="{ row }">
          <el-date-picker
            v-if="canWrite"
            v-model="draftOf(row).valid_until"
            type="date"
            value-format="YYYY-MM-DD"
            size="small"
            :clearable="!ownsCatalog"
            :disabled-date="disablePastDate"
            data-field="inline-valid-until"
            :placeholder="ownsCatalog ? '选择日期' : '长期有效'"
            style="width: 100%"
          />
          <span v-else :class="{ 'expired-text': row.is_expired }">{{ row.valid_until || "长期有效" }}</span>
        </template>
      </el-table-column>
      <el-table-column label="交付 / 集采" width="160">
        <template #default="{ row }">
          <div v-if="canWrite" class="inline-flags">
            <el-select
              v-model="draftOf(row).is_delivery_standard"
              size="small"
              clearable
              :value-on-clear="null"
              placeholder="交付"
            >
              <el-option label="交付:是" :value="true" />
              <el-option label="交付:否" :value="false" />
            </el-select>
            <el-select
              v-model="draftOf(row).is_centralized"
              size="small"
              clearable
              :value-on-clear="null"
              placeholder="集采"
            >
              <el-option label="集采:是" :value="true" />
              <el-option label="集采:否" :value="false" />
            </el-select>
          </div>
          <span v-else>{{ flagLabel(row.is_delivery_standard) }} / {{ flagLabel(row.is_centralized) }}</span>
        </template>
      </el-table-column>
      <el-table-column label="备注" min-width="150">
        <template #default="{ row }">
          <el-input
            v-if="canWrite"
            v-model="draftOf(row).remark"
            size="small"
            maxlength="500"
            data-field="inline-remark"
            placeholder="选填"
          />
          <span v-else>{{ row.remark || "—" }}</span>
        </template>
      </el-table-column>
      <el-table-column label="操作" :width="canWrite ? 210 : 80" fixed="right">
        <template #default="{ row }">
          <template v-if="canWrite && isRowDirty(row)">
            <el-button
              link
              type="primary"
              size="small"
              :loading="Boolean(savingIds[row.id])"
              data-action="save-inline"
              @click="saveRow(row)"
            >
              保存
            </el-button>
            <el-button link size="small" data-action="reset-inline" @click="resetRow(row)">还原</el-button>
          </template>
          <el-button link type="primary" size="small" data-action="detail" @click="emit('open-detail', row)">
            详情
          </el-button>
          <el-button
            v-if="canWrite"
            link
            type="primary"
            size="small"
            data-action="edit"
            @click="emit('edit-product', row)"
          >
            更多
          </el-button>
          <el-button
            v-if="canWrite"
            link
            type="danger"
            size="small"
            data-action="delete"
            @click="emit('delete-product', row)"
          >
            删除
          </el-button>
        </template>
      </el-table-column>
    </el-table>

    <div v-if="filteredProducts.length > 0" class="list-pagination">
      <el-pagination
        v-model:current-page="page"
        v-model:page-size="pageSize"
        :page-sizes="[10, 20, 50, 100]"
        :total="filteredProducts.length"
        background
        layout="total, sizes, prev, pager, next"
        size="small"
      />
    </div>
    </div>

    <template #footer>
      <div class="drawer-footer">
        <el-button @click="requestClose">关闭</el-button>
        <el-button
          v-if="canWrite && batchProducts.length > 0"
          :disabled="selectedRows.length === 0"
          :loading="submitting === 'selected'"
          data-action="submit-selected-drafts"
          @click="submitSelected"
        >
          提交选中{{ selectedRows.length ? `（${selectedRows.length}）` : "" }}
        </el-button>
        <el-button
          v-if="canWrite && batch && batch.draft_count > 0"
          type="primary"
          :loading="submitting === 'all'"
          data-action="submit-draft-batch"
          @click="submitWholeBatch"
        >
          整批提交审核
        </el-button>
      </div>
    </template>
  </el-drawer>
</template>

<style scoped>
.drawer-body {
  display: flex;
  flex-direction: column;
  gap: 12px;
  min-height: 200px;
}
.drawer-meta {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
}
.meta-text {
  font-size: var(--font-size-caption);
  color: var(--color-text-secondary);
}
.drawer-toolbar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
}
.batch-toolbar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 10px;
}
.drawer-toolbar-actions {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
}
.drawer-footer {
  display: flex;
  justify-content: flex-end;
  gap: 8px;
}
.inline-thumb {
  width: 40px;
  height: 40px;
  display: block;
  margin: 0 auto;
  border-radius: var(--radius-tag);
  background: var(--color-bg-subtle);
}
.inline-thumb-placeholder {
  display: grid;
  place-items: center;
  width: 100%;
  height: 100%;
  color: var(--color-text-muted);
}
.inline-flags {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 4px;
}
.inline-row-error {
  margin-top: 2px;
  font-size: var(--font-size-caption);
  color: var(--color-danger);
  line-height: 1.3;
}
.expired-text {
  color: var(--color-danger);
}
.list-pagination {
  display: flex;
  justify-content: flex-end;
  padding-top: var(--spacing-section);
}
</style>
