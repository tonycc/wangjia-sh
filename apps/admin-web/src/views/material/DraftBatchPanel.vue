<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { ElMessage, ElMessageBox } from "element-plus";
import type { ProductItem } from "../../api/material";
import { formatDateTime } from "../../api/workflow";
import { useMaterialStore } from "../../stores/material";
import { describeSubmitError } from "./approvalErrors";
import DraftBatchDetailDrawer from "./DraftBatchDetailDrawer.vue";
import { MAX_SUBMIT_PRODUCTS, type DraftBatchRow } from "./draftBatches";

const props = defineProps<{
  batches: DraftBatchRow[];
  loading: boolean;
  canWrite: boolean;
  brandNames: Map<string, string>;
  autoOpenBatchId?: string;
}>();

const emit = defineEmits<{
  (e: "changed"): void;
  (e: "open-detail", product: ProductItem): void;
  (e: "edit-product", product: ProductItem): void;
  (e: "delete-product", product: ProductItem): void;
  (e: "batch-category", products: ProductItem[]): void;
  (e: "error", message: string): void;
  (e: "clear-auto-open"): void;
}>();

const store = useMaterialStore();
const keyword = ref("");
const sourceKind = ref<"" | "import" | "manual">("");
const page = ref(1);
const pageSize = ref(20);
const drawerBatchId = ref("");
const busyId = ref("");

const filteredBatches = computed(() => {
  const kw = keyword.value.trim().toLocaleLowerCase();
  return props.batches.filter((batch) => {
    if (sourceKind.value && batch.source_kind !== sourceKind.value) return false;
    if (!kw) return true;
    if (batch.batch_no.toLocaleLowerCase().includes(kw)) return true;
    if (batch.title.toLocaleLowerCase().includes(kw)) return true;
    return batch.products.some(
      (product) => product.name.toLocaleLowerCase().includes(kw)
        || product.code.toLocaleLowerCase().includes(kw),
    );
  });
});

const pagedBatches = computed(() => {
  const start = (page.value - 1) * pageSize.value;
  return filteredBatches.value.slice(start, start + pageSize.value);
});

const drawerBatch = computed<DraftBatchRow | null>(
  () => props.batches.find((batch) => batch.id === drawerBatchId.value) ?? null,
);

watch([keyword, sourceKind, pageSize], () => {
  page.value = 1;
});

watch(
  () => filteredBatches.value.length,
  (total) => {
    const maxPage = Math.max(1, Math.ceil(total / pageSize.value));
    if (page.value > maxPage) page.value = maxPage;
  },
);

watch(
  [() => props.autoOpenBatchId, () => props.batches],
  ([targetId, batches]) => {
    if (!targetId) return;
    if (batches.some((batch) => batch.id === targetId)) {
      drawerBatchId.value = targetId;
      emit("clear-auto-open");
    }
  },
  { immediate: true },
);

watch(drawerBatch, (batch) => {
  if (drawerBatchId.value && !batch) {
    drawerBatchId.value = "";
  }
});

function openDetail(row: DraftBatchRow) {
  drawerBatchId.value = row.id;
}

async function submitBatch(row: DraftBatchRow) {
  if (row.source_kind === "manual" && row.products.length > MAX_SUBMIT_PRODUCTS) {
    emit("error", `单个批次最多提交 ${MAX_SUBMIT_PRODUCTS} 款产品，请进入详情分批提交`);
    return;
  }
  const confirmText = row.source_kind === "import"
    ? `将导入批次 ${row.batch_no} 中 ${row.draft_count} 款待提审草稿整批提交审核。确认提交？`
    : `将「${row.title}」中 ${row.draft_count} 款草稿打包提交审核，审核期间不可修改。确认提交？`;
  try {
    await ElMessageBox.confirm(confirmText, "整批提交审核", {
      type: "warning",
      confirmButtonText: "提交审核",
      cancelButtonText: "取消",
    });
  } catch {
    return;
  }
  busyId.value = row.id;
  try {
    const body = row.source_kind === "import" && row.batch_no !== "—"
      ? { import_batch_id: row.id }
      : { product_ids: row.products.map((product) => product.id) };
    const created = await store.submitApprovalBatch(body);
    ElMessage.success(created.status === "approved"
      ? `批次 ${created.batch_no} 已免审通过并上架`
      : `已提交审核，批次号 ${created.batch_no}`);
    emit("changed");
  } catch (error) {
    emit("error", describeSubmitError(error, new Map(store.products.map((product) => [product.id, product]))));
  } finally {
    busyId.value = "";
  }
}
</script>

<template>
  <section class="content-panel draft-batch-panel" data-view="batches-draft">
    <div class="batch-toolbar">
      <el-input
        v-model="keyword"
        clearable
        placeholder="搜索批次号 / 批次名称 / 产品名称"
        style="width: 260px"
      />
      <el-select v-model="sourceKind" clearable placeholder="全部批次来源" style="width: 160px">
        <el-option label="模板导入" value="import" />
        <el-option label="手工新建" value="manual" />
      </el-select>
    </div>

    <el-table
      :data="pagedBatches"
      v-loading="loading"
      class="data-table"
      empty-text="暂无草稿批次"
      row-key="id"
      style="width: 100%"
    >
      <el-table-column label="批次号" width="210">
        <template #default="{ row }"><span class="code-text">{{ row.batch_no }}</span></template>
      </el-table-column>
      <el-table-column label="批次名称与来源" min-width="240">
        <template #default="{ row }">
          <div class="cell-main">{{ row.title }}</div>
          <div class="cell-sub">
            {{ row.source_kind === "import" ? "模板导入" : "手工新建" }}
            <template v-if="row.source_kind === 'import'"> · {{ row.source_party_name || "运营方自建" }}</template>
          </div>
        </template>
      </el-table-column>
      <el-table-column label="产品数量" width="160">
        <template #default="{ row }">
          <div><strong>{{ row.draft_count }}</strong> 款待提审</div>
          <div v-if="row.uncategorized_count > 0 || row.expired_count > 0" class="cell-sub">
            <span v-if="row.uncategorized_count > 0">未分类 {{ row.uncategorized_count }} 款</span>
            <span v-if="row.uncategorized_count > 0 && row.expired_count > 0"> · </span>
            <span v-if="row.expired_count > 0" class="reject-text">已过期 {{ row.expired_count }} 款</span>
          </div>
        </template>
      </el-table-column>
      <el-table-column label="创建人" width="120">
        <template #default="{ row }">{{ row.created_by_name || "—" }}</template>
      </el-table-column>
      <el-table-column label="创建时间" width="160">
        <template #default="{ row }">{{ formatDateTime(row.created_at) }}</template>
      </el-table-column>
      <el-table-column label="操作" width="170" fixed="right">
        <template #default="{ row }">
          <el-button link type="primary" size="small" data-action="batch-detail" @click="openDetail(row)">详情</el-button>
          <el-button
            v-if="canWrite"
            link
            type="primary"
            size="small"
            :loading="busyId === row.id"
            data-action="submit-draft-batch"
            @click="submitBatch(row)"
          >
            提交审核
          </el-button>
        </template>
      </el-table-column>
    </el-table>

    <div v-if="filteredBatches.length > 0" class="list-pagination">
      <el-pagination
        v-model:current-page="page"
        v-model:page-size="pageSize"
        :page-sizes="[10, 20, 50, 100]"
        :total="filteredBatches.length"
        background
        layout="total, sizes, prev, pager, next"
        size="small"
      />
    </div>

    <DraftBatchDetailDrawer
      :batch="drawerBatch"
      :can-write="canWrite"
      :brand-names="brandNames"
      @close="drawerBatchId = ''"
      @changed="emit('changed')"
      @open-detail="(product: ProductItem) => emit('open-detail', product)"
      @edit-product="(product: ProductItem) => emit('edit-product', product)"
      @delete-product="(product: ProductItem) => emit('delete-product', product)"
      @batch-category="(products: ProductItem[]) => emit('batch-category', products)"
      @error="(message: string) => emit('error', message)"
    />
  </section>
</template>

<style scoped>
.batch-toolbar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 10px;
  margin-bottom: 12px;
}
.cell-main {
  color: var(--color-text-heading);
}
.cell-sub {
  margin-top: 2px;
  font-size: var(--font-size-caption);
  color: var(--color-text-secondary);
}
.reject-text {
  color: var(--color-danger);
}
.list-pagination {
  display: flex;
  justify-content: flex-end;
  padding-top: var(--spacing-section);
}
</style>
