<script setup lang="ts">
import { ref, onMounted } from "vue";
import { ElMessageBox } from "element-plus";
import { useMaterialStore } from "../../stores/material";
import { getErrorMessage } from "../../api/client";
import type { ProductItem } from "../../api/material";

const store = useMaterialStore();
const errorMsg = ref("");

// Dialog state
const dialogVisible = ref(false);
const dialogIsEdit = ref(false);
const dialogId = ref("");
const dialogCode = ref("");
const dialogName = ref("");
const dialogCategoryId = ref("");
const dialogBrandId = ref("");
const dialogDescription = ref("");

function openCreate() {
  dialogIsEdit.value = false;
  dialogId.value = "";
  dialogCode.value = "";
  dialogName.value = "";
  dialogCategoryId.value = "";
  dialogBrandId.value = "";
  dialogDescription.value = "";
  dialogVisible.value = true;
}

function openEdit(row: ProductItem) {
  dialogIsEdit.value = true;
  dialogId.value = row.id;
  dialogCode.value = row.code;
  dialogName.value = row.name;
  dialogCategoryId.value = row.category_id;
  dialogBrandId.value = row.brand_id;
  dialogDescription.value = row.description || "";
  dialogVisible.value = true;
}

async function handleSubmit() {
  errorMsg.value = "";
  try {
    if (dialogIsEdit.value) {
      await store.editProduct(dialogId.value, {
        name: dialogName.value || undefined,
        description: dialogDescription.value || undefined,
      });
    } else {
      await store.addProduct({
        code: dialogCode.value,
        name: dialogName.value,
        category_id: dialogCategoryId.value,
        brand_id: dialogBrandId.value,
        description: dialogDescription.value || undefined,
      });
    }
    dialogVisible.value = false;
  } catch (err) {
    errorMsg.value = getErrorMessage(err);
  }
}

async function handleDelete(row: ProductItem) {
  try {
    await ElMessageBox.confirm(
      `确定要删除产品「${row.name}」吗？`,
      "删除产品",
      { confirmButtonText: "确定", cancelButtonText: "取消", type: "warning" },
    );
  } catch {
    return;
  }
  errorMsg.value = "";
  try {
    await store.removeProduct(row.id);
  } catch (err) {
    errorMsg.value = getErrorMessage(err);
  }
}

function flattenCategories(nodes: typeof store.categoryTree): { id: string; name: string }[] {
  const result: { id: string; name: string }[] = [];
  function walk(nodes: { id: string; name: string; children: typeof store.categoryTree }[]) {
    for (const n of nodes) {
      result.push({ id: n.id, name: n.name });
      if (n.children && n.children.length > 0) walk(n.children);
    }
  }
  walk(nodes);
  return result;
}

onMounted(async () => {
  try {
    await Promise.all([store.loadProducts(), store.loadCategories(), store.loadBrands()]);
  } catch (err) {
    errorMsg.value = getErrorMessage(err);
  }
});
</script>

<template>
  <div class="product-page">
    <div class="ops-toolbar">
      <div>
        <h2 class="page-title">产品管理</h2>
        <p class="page-subtitle">管理可售产品（卡片商品）</p>
      </div>
      <el-button type="primary" @click="openCreate">新建产品</el-button>
    </div>

    <el-alert
      v-if="errorMsg"
      :title="errorMsg"
      type="error"
      show-icon
      @close="errorMsg = ''"
    />

    <div class="content-panel">
      <el-table :data="store.products" v-loading="store.productsLoading" style="width: 100%">
        <el-table-column label="产品编号" width="140">
          <template #default="{ row }">
            <span class="code-text">{{ row.code }}</span>
          </template>
        </el-table-column>
        <el-table-column prop="name" label="产品名称" min-width="160" />
        <el-table-column label="所属类目" width="140">
          <template #default="{ row }">
            {{
              flattenCategories(store.categoryTree).find((c) => c.id === row.category_id)?.name || row.category_id
            }}
          </template>
        </el-table-column>
        <el-table-column label="所属品牌" width="140">
          <template #default="{ row }">
            {{ store.brands.find((b) => b.id === row.brand_id)?.name || row.brand_id }}
          </template>
        </el-table-column>
        <el-table-column label="描述" min-width="160">
          <template #default="{ row }">{{ row.description || "-" }}</template>
        </el-table-column>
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
      :title="dialogIsEdit ? '编辑产品' : '新建产品'"
      width="480px"
    >
      <el-form label-position="top">
        <el-form-item label="产品 Code" v-if="!dialogIsEdit">
          <el-input v-model="dialogCode" placeholder="如：floor_tile_800" />
        </el-form-item>
        <el-form-item label="产品名称">
          <el-input v-model="dialogName" placeholder="如：800x800 地砖" />
        </el-form-item>
        <el-form-item label="所属类目">
          <el-select v-model="dialogCategoryId" placeholder="选择类目" style="width: 100%">
            <el-option
              v-for="item in flattenCategories(store.categoryTree)"
              :key="item.id"
              :label="item.name"
              :value="item.id"
            />
          </el-select>
        </el-form-item>
        <el-form-item label="所属品牌">
          <el-select v-model="dialogBrandId" placeholder="选择品牌" style="width: 100%">
            <el-option
              v-for="item in store.brands"
              :key="item.id"
              :label="item.name"
              :value="item.id"
            />
          </el-select>
        </el-form-item>
        <el-form-item label="描述（选填）">
          <el-input
            v-model="dialogDescription"
            type="textarea"
            :rows="2"
            placeholder="产品简要说明"
          />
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
.product-page {
  display: flex;
  flex-direction: column;
  gap: 18px;
}
</style>
