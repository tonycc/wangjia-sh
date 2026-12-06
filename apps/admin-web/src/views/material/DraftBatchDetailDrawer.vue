<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { ElMessage, ElMessageBox } from "element-plus";
import { Picture } from "@element-plus/icons-vue";
import type { ProductItem } from "../../api/material";
import { formatDateTime } from "../../api/workflow";
import { useMaterialStore } from "../../stores/material";
import { describeSubmitError } from "./approvalErrors";
import { MAX_SUBMIT_PRODUCTS, type DraftBatchRow } from "./draftBatches";

const props = defineProps<{
  batch: DraftBatchRow | null;
  canWrite: boolean;
  brandNames: Map<string, string>;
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

const selectedIds = ref<string[]>([]);
const submitting = ref<"" | "selected" | "all">("");
const errorMsg = ref("");

const products = computed(() => props.batch?.products ?? []);
const productById = computed(() => new Map(store.products.map((product) => [product.id, product])));
const selectedProducts = computed(() => {
  const idSet = new Set(selectedIds.value);
  return products.value.filter((product) => idSet.has(product.id));
});
const allSelected = computed(
  () => products.value.length > 0 && selectedIds.value.length === products.value.length,
);
const someSelected = computed(
  () => selectedIds.value.length > 0 && selectedIds.value.length < products.value.length,
);

watch(() => props.batch?.id, () => {
  selectedIds.value = [];
  errorMsg.value = "";
});

watch(products, (list) => {
  const validIds = new Set(list.map((product) => product.id));
  const kept = selectedIds.value.filter((id) => validIds.has(id));
  if (kept.length !== selectedIds.value.length) selectedIds.value = kept;
});

function toggleAll(checked: boolean) {
  selectedIds.value = checked ? products.value.map((product) => product.id) : [];
}

function toggleItem(productId: string, checked: boolean) {
  selectedIds.value = checked
    ? [...new Set([...selectedIds.value, productId])]
    : selectedIds.value.filter((id) => id !== productId);
}

function productSummary(product: ProductItem) {
  const brand = product.brand_id ? props.brandNames.get(product.brand_id) : "";
  const validity = product.valid_until ? `有效期 ${product.valid_until}` : "长期有效";
  return [brand, product.model, product.specs, product.price || "暂无价格", validity]
    .map((part) => part?.trim())
    .filter(Boolean)
    .join(" · ");
}

function triggerBatchCategory() {
  if (selectedProducts.value.length === 0) return;
  emit("batch-category", selectedProducts.value);
}

async function submitSelected() {
  const ids = selectedProducts.value.map((product) => product.id);
  if (ids.length === 0) return;
  if (ids.length > MAX_SUBMIT_PRODUCTS) {
    errorMsg.value = `单个批次最多提交 ${MAX_SUBMIT_PRODUCTS} 款产品，请分批提交`;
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
  errorMsg.value = "";
  try {
    const created = await store.submitApprovalBatch({ product_ids: ids });
    selectedIds.value = [];
    ElMessage.success(created.status === "approved"
      ? `批次 ${created.batch_no} 已免审通过并上架`
      : `已提交审核，批次号 ${created.batch_no}`);
    emit("changed");
  } catch (error) {
    const message = describeSubmitError(error, productById.value);
    errorMsg.value = message;
    emit("error", message);
  } finally {
    submitting.value = "";
  }
}

async function submitWholeBatch() {
  const batch = props.batch;
  if (!batch) return;
  if (batch.source_kind === "manual" && batch.products.length > MAX_SUBMIT_PRODUCTS) {
    errorMsg.value = `单个批次最多提交 ${MAX_SUBMIT_PRODUCTS} 款产品，请分批勾选提交`;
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
  errorMsg.value = "";
  try {
    const body = batch.source_kind === "import" && batch.batch_no !== "—"
      ? { import_batch_id: batch.id }
      : { product_ids: batch.products.map((product) => product.id) };
    const created = await store.submitApprovalBatch(body);
    selectedIds.value = [];
    ElMessage.success(created.status === "approved"
      ? `批次 ${created.batch_no} 已免审通过并上架`
      : `已提交审核，批次号 ${created.batch_no}`);
    emit("changed");
    emit("close");
  } catch (error) {
    const message = describeSubmitError(error, productById.value);
    errorMsg.value = message;
    emit("error", message);
  } finally {
    submitting.value = "";
  }
}
</script>

<template>
  <el-drawer
    v-model="visible"
    size="760px"
    class="draft-batch-detail-drawer"
    :title="batch ? `草稿批次详情 · ${batch.title}` : '草稿批次详情'"
    destroy-on-close
  >
    <div class="drawer-body">
      <el-alert v-if="errorMsg" :title="errorMsg" type="error" show-icon @close="errorMsg = ''" />
      <template v-if="batch">
        <div class="drawer-meta">
          <span v-if="batch.batch_no !== '—'" class="code-text">{{ batch.batch_no }}</span>
          <span class="status-tag closed">{{ batch.source_kind === "import" ? "模板导入" : "手工新建" }}</span>
          <span class="status-tag pending">草稿</span>
          <span class="meta-text">
            <template v-if="batch.source_kind === 'import'">{{ batch.source_party_name || "运营方自建" }} · </template>
            <template v-if="batch.created_by_name">创建人 {{ batch.created_by_name }} · </template>
            创建于 {{ formatDateTime(batch.created_at) }}
          </span>
        </div>

        <div class="items-block">
          <div class="items-header">
            <div class="items-header-left">
              <el-checkbox
                v-if="canWrite && products.length > 0"
                :model-value="allSelected"
                :indeterminate="someSelected"
                data-action="select-all-drafts"
                @update:model-value="(checked: unknown) => toggleAll(Boolean(checked))"
              >
                全选
              </el-checkbox>
              <div class="block-title">批次内草稿明细（共 {{ products.length }} 款）</div>
            </div>
            <el-button
              v-if="canWrite && products.length > 0"
              size="small"
              :disabled="selectedIds.length === 0"
              data-action="batch-category-drafts"
              @click="triggerBatchCategory"
            >
              批量设置类目{{ selectedIds.length ? `（${selectedIds.length}）` : "" }}
            </el-button>
          </div>
          <div v-if="products.length > 0" class="item-list">
            <div v-for="product in products" :key="product.id" class="item-row" data-field="draft-batch-item">
              <div class="item-main">
                <el-checkbox
                  v-if="canWrite"
                  :model-value="selectedIds.includes(product.id)"
                  :aria-label="`选择${product.name}`"
                  @update:model-value="(checked: unknown) => toggleItem(product.id, Boolean(checked))"
                />
                <el-image v-if="product.image_url" class="item-thumb" :src="product.image_url" fit="contain">
                  <template #error>
                    <div class="item-thumb-placeholder"><el-icon><Picture /></el-icon></div>
                  </template>
                </el-image>
                <div v-else class="item-thumb">
                  <div class="item-thumb-placeholder"><el-icon><Picture /></el-icon></div>
                </div>
                <div class="item-info">
                  <div class="item-name">
                    <span>{{ product.name }}</span>
                    <span class="code-text">{{ product.code }}</span>
                    <el-tag v-if="!product.category_id" type="warning" size="small">未分类</el-tag>
                    <el-tag v-if="product.is_expired" type="danger" size="small">已过期</el-tag>
                  </div>
                  <div class="meta-text" :class="{ 'expired-text': product.is_expired }">
                    {{ productSummary(product) }}
                  </div>
                </div>
                <div class="item-actions">
                  <el-button link type="primary" size="small" data-action="detail" @click="emit('open-detail', product)">
                    详情
                  </el-button>
                  <el-button
                    v-if="canWrite"
                    link
                    type="primary"
                    size="small"
                    data-action="edit"
                    @click="emit('edit-product', product)"
                  >
                    编辑
                  </el-button>
                  <el-button
                    v-if="canWrite"
                    link
                    type="danger"
                    size="small"
                    data-action="delete"
                    @click="emit('delete-product', product)"
                  >
                    删除
                  </el-button>
                </div>
              </div>
            </div>
          </div>
          <el-empty v-else description="该批次暂无草稿产品" />
        </div>
      </template>
    </div>

    <template #footer>
      <div class="drawer-footer">
        <el-button @click="visible = false">关闭</el-button>
        <el-button
          v-if="canWrite && products.length > 0"
          :disabled="selectedIds.length === 0"
          :loading="submitting === 'selected'"
          data-action="submit-selected-drafts"
          @click="submitSelected"
        >
          提交选中{{ selectedIds.length ? `（${selectedIds.length}）` : "" }}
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
  gap: var(--spacing-section);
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
.expired-text {
  color: var(--color-danger);
}
.items-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 8px;
}
.items-header-left {
  display: flex;
  align-items: center;
  gap: 12px;
}
.block-title {
  font-size: var(--font-size-body);
  font-weight: 600;
  color: var(--color-text-heading);
}
.item-list {
  border: 1px solid var(--color-border);
  border-radius: var(--radius-card);
}
.item-row {
  padding: 10px 12px;
  border-bottom: 1px solid var(--color-border);
}
.item-row:last-child {
  border-bottom: 0;
}
.item-main {
  display: flex;
  align-items: center;
  gap: 12px;
}
.item-thumb {
  flex-shrink: 0;
  width: 44px;
  height: 44px;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-button);
  background: var(--color-bg-base);
}
.item-thumb-placeholder {
  display: flex;
  align-items: center;
  justify-content: center;
  width: 100%;
  height: 100%;
  color: var(--color-text-muted);
}
.item-info {
  flex: 1;
  min-width: 0;
}
.item-name {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
  font-size: var(--font-size-body);
  color: var(--color-text-heading);
}
.item-actions {
  display: flex;
  align-items: center;
  flex-shrink: 0;
}
.drawer-footer {
  display: flex;
  justify-content: flex-end;
  gap: 8px;
}
</style>
