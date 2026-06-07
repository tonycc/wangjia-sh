<script setup lang="ts">
import { ref, onMounted } from "vue";
import { ElMessageBox } from "element-plus";
import { useMaterialStore } from "../../stores/material";
import { getErrorMessage } from "../../api/client";
import type { PriceList } from "../../api/material";

const store = useMaterialStore();
const errorMsg = ref("");

// Create / Edit dialog
const dialogVisible = ref(false);
const dialogIsEdit = ref(false);
const dialogId = ref("");
const dialogCode = ref("");
const dialogName = ref("");
const dialogEffectiveFrom = ref("");
const dialogEffectiveTo = ref("");

// Items expand
const expandedRows = ref<Set<string>>(new Set());

function toggleExpand(id: string) {
  if (expandedRows.value.has(id)) {
    expandedRows.value.delete(id);
  } else {
    expandedRows.value.add(id);
  }
}

function openCreate() {
  dialogIsEdit.value = false;
  dialogId.value = "";
  dialogCode.value = "";
  dialogName.value = "";
  dialogEffectiveFrom.value = "";
  dialogEffectiveTo.value = "";
  dialogVisible.value = true;
}

function openEdit(row: PriceList) {
  if (row.status !== "draft") return;
  dialogIsEdit.value = true;
  dialogId.value = row.id;
  dialogCode.value = row.code;
  dialogName.value = row.name;
  dialogEffectiveFrom.value = row.effective_from?.slice(0, 10) || "";
  dialogEffectiveTo.value = row.effective_to?.slice(0, 10) || "";
  dialogVisible.value = true;
}

async function handleSubmit() {
  errorMsg.value = "";
  try {
    if (dialogIsEdit.value) {
      await store.editPriceList(dialogId.value, {
        name: dialogName.value || undefined,
        effective_from: dialogEffectiveFrom.value || undefined,
        effective_to: dialogEffectiveTo.value || undefined,
      });
    } else {
      await store.addPriceList({
        code: dialogCode.value,
        name: dialogName.value,
        effective_from: dialogEffectiveFrom.value,
        effective_to: dialogEffectiveTo.value || undefined,
      });
    }
    dialogVisible.value = false;
  } catch (err) {
    errorMsg.value = getErrorMessage(err);
  }
}

async function handlePublish(row: PriceList) {
  try {
    await ElMessageBox.confirm(
      `确定要发布价目表「${row.name}」吗？发布后状态将变为已发布。`,
      "发布价目表",
      { confirmButtonText: "确定", cancelButtonText: "取消", type: "warning" },
    );
  } catch {
    return;
  }
  errorMsg.value = "";
  try {
    await store.publishPrice(row.id);
  } catch (err) {
    errorMsg.value = getErrorMessage(err);
  }
}

async function handleArchive(row: PriceList) {
  try {
    await ElMessageBox.confirm(
      `确定要归档价目表「${row.name}」吗？归档后将不可再修改。`,
      "归档价目表",
      { confirmButtonText: "确定", cancelButtonText: "取消", type: "warning" },
    );
  } catch {
    return;
  }
  errorMsg.value = "";
  try {
    await store.archivePrice(row.id);
  } catch (err) {
    errorMsg.value = getErrorMessage(err);
  }
}

function statusTagType(status: string): string {
  switch (status) {
    case "draft": return "info";
    case "published": return "success";
    case "archived": return "warning";
    default: return "";
  }
}

function statusLabel(status: string): string {
  switch (status) {
    case "draft": return "草稿";
    case "published": return "已发布";
    case "archived": return "已归档";
    default: return status;
  }
}

onMounted(async () => {
  try {
    await store.loadPriceLists();
  } catch (err) {
    errorMsg.value = getErrorMessage(err);
  }
});
</script>

<template>
  <div class="price-list-page">
    <div class="ops-toolbar">
      <div>
        <h2 class="page-title">价目表管理</h2>
        <p class="page-subtitle">管理材料价目表生命周期（草稿 / 发布 / 归档）</p>
      </div>
      <el-button type="primary" @click="openCreate">新建草稿</el-button>
    </div>

    <el-alert
      v-if="errorMsg"
      :title="errorMsg"
      type="error"
      show-icon
      @close="errorMsg = ''"
    />

    <div v-if="store.priceLists.length === 0 && !store.priceListsLoading" class="content-panel">
      <p class="muted">暂无价目表</p>
    </div>

    <div
      v-for="item in store.priceLists"
      :key="item.id"
      class="content-panel price-list-card"
    >
      <div class="price-list-header" @click="toggleExpand(item.id)">
        <div class="price-list-info">
          <div class="price-list-name">
            {{ item.name }}
            <el-tag :type="statusTagType(item.status)" size="small" class="status-tag">
              {{ statusLabel(item.status) }}
            </el-tag>
          </div>
          <div class="price-list-meta">
            <span class="code-text">{{ item.code }}</span>
            <span class="muted">生效日期：{{ item.effective_from?.slice(0, 10) || "-" }}</span>
            <span v-if="item.effective_to" class="muted">至 {{ item.effective_to.slice(0, 10) }}</span>
            <span class="muted">{{ item.items.length }} 个 SKU</span>
          </div>
        </div>
        <div class="price-list-actions">
          <el-button
            v-if="item.status === 'draft'"
            size="small"
            text
            @click.stop="openEdit(item)"
          >
            编辑
          </el-button>
          <el-button
            v-if="item.status === 'draft'"
            size="small"
            text
            type="success"
            @click.stop="handlePublish(item)"
          >
            发布
          </el-button>
          <el-button
            v-if="item.status === 'published'"
            size="small"
            text
            type="warning"
            @click.stop="handleArchive(item)"
          >
            归档
          </el-button>
        </div>
      </div>

      <!-- Expanded items -->
      <div v-if="expandedRows.has(item.id)" class="price-items">
        <el-table v-if="item.items.length > 0" :data="item.items" size="small" style="width: 100%">
          <el-table-column label="SKU 编号" width="160">
            <template #default="{ row }">
              <span class="code-text">{{ row.sku_code || row.sku_id }}</span>
            </template>
          </el-table-column>
          <el-table-column label="SKU 名称" min-width="160">
            <template #default="{ row }">
              {{ row.sku_name || row.sku_id }}
            </template>
          </el-table-column>
          <el-table-column label="单价" width="140">
            <template #default="{ row }">
              {{ row.currency }} {{ row.unit_price }}
            </template>
          </el-table-column>
          <el-table-column label="备注" min-width="140">
            <template #default="{ row }">{{ row.notes || "-" }}</template>
          </el-table-column>
        </el-table>
        <p v-else class="muted">该价目表暂无条目</p>
      </div>
    </div>

    <!-- Create / Edit Dialog -->
    <el-dialog
      v-model="dialogVisible"
      :title="dialogIsEdit ? '编辑价目表' : '新建价目表'"
      width="480px"
    >
      <el-form label-position="top">
        <el-form-item label="价目表 Code" v-if="!dialogIsEdit">
          <el-input v-model="dialogCode" placeholder="如：pl_2025q1" />
        </el-form-item>
        <el-form-item label="名称">
          <el-input v-model="dialogName" placeholder="如：2025 Q1 材料价格" />
        </el-form-item>
        <el-form-item label="生效日期">
          <el-input v-model="dialogEffectiveFrom" placeholder="YYYY-MM-DD" />
        </el-form-item>
        <el-form-item label="失效日期（选填）">
          <el-input v-model="dialogEffectiveTo" placeholder="YYYY-MM-DD" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="dialogVisible = false">取消</el-button>
        <el-button type="primary" @click="handleSubmit">
          {{ dialogIsEdit ? "保存" : "创建" }}
        </el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.price-list-page {
  display: flex;
  flex-direction: column;
  gap: 18px;
}
.price-list-card {
  cursor: default;
}
.price-list-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  cursor: pointer;
  user-select: none;
}
.price-list-info {
  flex: 1;
  min-width: 0;
}
.price-list-name {
  font-size: 15px;
  font-weight: 600;
  color: #202722;
  display: flex;
  align-items: center;
  gap: 10px;
  margin-bottom: 6px;
}
.status-tag {
  flex-shrink: 0;
}
.price-list-meta {
  display: flex;
  align-items: center;
  gap: 16px;
  font-size: 12px;
}
.price-list-actions {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-shrink: 0;
}
.price-items {
  margin-top: 16px;
  padding-top: 16px;
  border-top: 1px solid #dde5d9;
}
</style>
