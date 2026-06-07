<script setup lang="ts">
import { ref, onMounted } from "vue";
import { ElMessageBox } from "element-plus";
import { useMaterialStore } from "../../stores/material";
import { getErrorMessage } from "../../api/client";
import type { SkuItem } from "../../api/material";

const store = useMaterialStore();
const errorMsg = ref("");

// Dialog state
const dialogVisible = ref(false);
const dialogIsEdit = ref(false);
const dialogId = ref("");
const dialogCode = ref("");
const dialogName = ref("");
const dialogProductId = ref("");
const dialogSpec = ref("");
const dialogUnit = ref("");

function openCreate() {
  dialogIsEdit.value = false;
  dialogId.value = "";
  dialogCode.value = "";
  dialogName.value = "";
  dialogProductId.value = "";
  dialogSpec.value = "";
  dialogUnit.value = "";
  dialogVisible.value = true;
}

function openEdit(row: SkuItem) {
  dialogIsEdit.value = true;
  dialogId.value = row.id;
  dialogCode.value = row.code;
  dialogName.value = row.name;
  dialogProductId.value = row.product_id;
  dialogSpec.value = row.spec || "";
  dialogUnit.value = row.unit;
  dialogVisible.value = true;
}

async function handleSubmit() {
  errorMsg.value = "";
  try {
    if (dialogIsEdit.value) {
      await store.editSku(dialogId.value, {
        name: dialogName.value || undefined,
        spec: dialogSpec.value || undefined,
        unit: dialogUnit.value || undefined,
      });
    } else {
      await store.addSku({
        code: dialogCode.value,
        name: dialogName.value,
        product_id: dialogProductId.value,
        spec: dialogSpec.value || undefined,
        unit: dialogUnit.value,
      });
    }
    dialogVisible.value = false;
  } catch (err) {
    errorMsg.value = getErrorMessage(err);
  }
}

async function handleDelete(row: SkuItem) {
  try {
    await ElMessageBox.confirm(
      `确定要删除 SKU「${row.name}」吗？`,
      "删除 SKU",
      { confirmButtonText: "确定", cancelButtonText: "取消", type: "warning" },
    );
  } catch {
    return;
  }
  errorMsg.value = "";
  try {
    await store.removeSku(row.id);
  } catch (err) {
    errorMsg.value = getErrorMessage(err);
  }
}

onMounted(async () => {
  try {
    await Promise.all([store.loadSkus(), store.loadProducts()]);
  } catch (err) {
    errorMsg.value = getErrorMessage(err);
  }
});
</script>

<template>
  <div class="sku-page">
    <div class="ops-toolbar">
      <div>
        <h2 class="page-title">SKU 管理</h2>
        <p class="page-subtitle">管理单个库存单位（SKU）</p>
      </div>
      <el-button type="primary" @click="openCreate">新建 SKU</el-button>
    </div>

    <el-alert
      v-if="errorMsg"
      :title="errorMsg"
      type="error"
      show-icon
      @close="errorMsg = ''"
    />

    <div class="content-panel">
      <el-table :data="store.skus" v-loading="store.skusLoading" style="width: 100%">
        <el-table-column label="SKU 编号" width="140">
          <template #default="{ row }">
            <span class="code-text">{{ row.code }}</span>
          </template>
        </el-table-column>
        <el-table-column prop="name" label="名称" min-width="160" />
        <el-table-column label="所属产品" width="140">
          <template #default="{ row }">
            {{ store.products.find((p) => p.id === row.product_id)?.name || row.product_id }}
          </template>
        </el-table-column>
        <el-table-column label="规格" width="120">
          <template #default="{ row }">{{ row.spec || "-" }}</template>
        </el-table-column>
        <el-table-column prop="unit" label="单位" width="70" />
        <el-table-column label="状态" width="100">
          <template #default="{ row }">
            <el-tag v-if="row.status === 'active'" type="success" size="small">启用</el-tag>
            <el-tag v-else-if="row.status === 'inactive'" type="info" size="small">停用</el-tag>
            <el-tag v-else size="small">{{ row.status }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="160">
          <template #default="{ row }">
            <el-button size="small" text @click="openEdit(row)">编辑</el-button>
            <el-button size="small" text type="danger" @click="handleDelete(row)">
              删除
            </el-button>
          </template>
        </el-table-column>
      </el-table>
    </div>

    <!-- Create / Edit Dialog -->
    <el-dialog
      v-model="dialogVisible"
      :title="dialogIsEdit ? '编辑 SKU' : '新建 SKU'"
      width="480px"
    >
      <el-form label-position="top">
        <el-form-item label="SKU Code" v-if="!dialogIsEdit">
          <el-input v-model="dialogCode" placeholder="如：sk_floor_tile_800_001" />
        </el-form-item>
        <el-form-item label="名称">
          <el-input v-model="dialogName" placeholder="SKU 名称" />
        </el-form-item>
        <el-form-item label="所属产品">
          <el-select v-model="dialogProductId" placeholder="选择产品" style="width: 100%">
            <el-option
              v-for="item in store.products"
              :key="item.id"
              :label="item.name"
              :value="item.id"
            />
          </el-select>
        </el-form-item>
        <el-form-item label="规格（选填）">
          <el-input v-model="dialogSpec" placeholder="如：800x800mm" />
        </el-form-item>
        <el-form-item label="单位">
          <el-input v-model="dialogUnit" placeholder="如：片、平方米" />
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
.sku-page {
  display: flex;
  flex-direction: column;
  gap: 18px;
}
</style>
