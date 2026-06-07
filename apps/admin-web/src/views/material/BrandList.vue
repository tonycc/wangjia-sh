<script setup lang="ts">
import { ref, onMounted } from "vue";
import { ElMessageBox } from "element-plus";
import { useMaterialStore } from "../../stores/material";
import { getErrorMessage } from "../../api/client";
import type { BrandItem } from "../../api/material";

const store = useMaterialStore();
const errorMsg = ref("");

// Dialog state
const dialogVisible = ref(false);
const dialogIsEdit = ref(false);
const dialogId = ref("");
const dialogCode = ref("");
const dialogName = ref("");
const dialogCountry = ref("");

function openCreate() {
  dialogIsEdit.value = false;
  dialogId.value = "";
  dialogCode.value = "";
  dialogName.value = "";
  dialogCountry.value = "";
  dialogVisible.value = true;
}

function openEdit(row: BrandItem) {
  dialogIsEdit.value = true;
  dialogId.value = row.id;
  dialogCode.value = row.code;
  dialogName.value = row.name;
  dialogCountry.value = row.country || "";
  dialogVisible.value = true;
}

async function handleSubmit() {
  errorMsg.value = "";
  try {
    if (dialogIsEdit.value) {
      await store.editBrand(dialogId.value, {
        name: dialogName.value || undefined,
        country: dialogCountry.value || undefined,
      });
    } else {
      await store.addBrand({
        code: dialogCode.value,
        name: dialogName.value,
        country: dialogCountry.value || undefined,
      });
    }
    dialogVisible.value = false;
  } catch (err) {
    errorMsg.value = getErrorMessage(err);
  }
}

async function handleDelete(row: BrandItem) {
  try {
    await ElMessageBox.confirm(
      `确定要删除品牌「${row.name}」吗？`,
      "删除品牌",
      { confirmButtonText: "确定", cancelButtonText: "取消", type: "warning" },
    );
  } catch {
    return;
  }
  errorMsg.value = "";
  try {
    await store.removeBrand(row.id);
  } catch (err) {
    errorMsg.value = getErrorMessage(err);
  }
}

onMounted(async () => {
  try {
    await store.loadBrands();
  } catch (err) {
    errorMsg.value = getErrorMessage(err);
  }
});
</script>

<template>
  <div class="brand-page">
    <div class="ops-toolbar">
      <div>
        <h2 class="page-title">品牌管理</h2>
        <p class="page-subtitle">管理材料品牌</p>
      </div>
      <el-button type="primary" @click="openCreate">新建品牌</el-button>
    </div>

    <el-alert
      v-if="errorMsg"
      :title="errorMsg"
      type="error"
      show-icon
      @close="errorMsg = ''"
    />

    <div class="content-panel">
      <el-table :data="store.brands" v-loading="store.brandsLoading" style="width: 100%">
        <el-table-column label="品牌编号" width="140">
          <template #default="{ row }">
            <span class="code-text">{{ row.code }}</span>
          </template>
        </el-table-column>
        <el-table-column prop="name" label="品牌名称" min-width="160" />
        <el-table-column label="国家/地区" width="120">
          <template #default="{ row }">{{ row.country || "-" }}</template>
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
      :title="dialogIsEdit ? '编辑品牌' : '新建品牌'"
      width="480px"
    >
      <el-form label-position="top">
        <el-form-item label="品牌 Code" v-if="!dialogIsEdit">
          <el-input v-model="dialogCode" placeholder="如：marcopolo" />
        </el-form-item>
        <el-form-item label="品牌名称">
          <el-input v-model="dialogName" placeholder="如：马可波罗" />
        </el-form-item>
        <el-form-item label="国家/地区（选填）">
          <el-input v-model="dialogCountry" placeholder="如：中国" />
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
.brand-page {
  display: flex;
  flex-direction: column;
  gap: 18px;
}
</style>
