<script setup lang="ts">
import { computed, ref, onMounted } from "vue";
import { ElMessageBox } from "element-plus";
import { useMaterialStore } from "../../stores/material";
import { getErrorMessage } from "../../api/client";
import type { BrandItem } from "../../api/material";
import { useLocalPagination } from "../../composables/useLocalPagination";

const store = useMaterialStore();
const errorMsg = ref("");
const {
  currentPage,
  pageSize,
  total,
  pagedItems: pagedBrands,
} = useLocalPagination(computed(() => store.brands));

// Dialog state
const dialogVisible = ref(false);
const dialogIsEdit = ref(false);
const dialogId = ref("");
const dialogName = ref("");
const dialogCountry = ref("");
const dialogDescription = ref("");
const dialogStatus = ref<"active" | "inactive">("active");
const submitting = ref(false);

function openCreate() {
  dialogIsEdit.value = false;
  dialogId.value = "";
  dialogName.value = "";
  dialogCountry.value = "";
  dialogDescription.value = "";
  dialogStatus.value = "active";
  dialogVisible.value = true;
}

function productListHref(row: BrandItem) {
  const params = new URLSearchParams({ brand_id: row.id });
  return `/supply/materials/products?${params.toString()}`;
}

function openEdit(row: BrandItem) {
  dialogIsEdit.value = true;
  dialogId.value = row.id;
  dialogName.value = row.name;
  dialogCountry.value = row.country || "";
  dialogDescription.value = row.description || "";
  dialogStatus.value = row.status === "inactive" ? "inactive" : "active";
  dialogVisible.value = true;
}

async function handleSubmit() {
  errorMsg.value = "";
  if (!dialogName.value.trim()) {
    errorMsg.value = "品牌名称不能为空";
    return;
  }
  submitting.value = true;
  try {
    if (dialogIsEdit.value) {
      await store.editBrand(dialogId.value, {
        name: dialogName.value || undefined,
        country: dialogCountry.value || null,
        description: dialogDescription.value || null,
        status: dialogStatus.value,
      });
    } else {
      await store.addBrand({
        name: dialogName.value,
        country: dialogCountry.value || null,
        description: dialogDescription.value || null,
      });
    }
    dialogVisible.value = false;
  } catch (err) {
    errorMsg.value = getErrorMessage(err);
  } finally {
    submitting.value = false;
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
  <div class="ops-page">
    <el-alert
      v-if="errorMsg || store.error"
      :title="errorMsg || store.error"
      type="error"
      show-icon
      @close="errorMsg = ''; store.clearError()"
    />

    <div class="content-panel">
      <div class="panel-actions">
        <el-button type="primary" @click="openCreate">新建品牌</el-button>
      </div>
      <el-table :data="pagedBrands" v-loading="store.brandsLoading" class="data-table" empty-text="暂无品牌" style="width: 100%">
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
        <el-table-column label="操作" width="220" fixed="right">
          <template #default="{ row }">
            <el-button
              link
              type="primary"
              size="small"
              tag="a"
              :href="productListHref(row)"
              target="_blank"
              rel="noopener"
              data-action="view-brand-products"
            >
              查看产品
            </el-button>
            <el-button link type="primary" size="small" @click="openEdit(row)">编辑</el-button>
            <el-button link type="danger" size="small" @click="handleDelete(row)">删除</el-button>
          </template>
        </el-table-column>
      </el-table>
      <div v-if="total > 0" class="table-footer">
        <span class="footer-total">共 {{ total }} 个品牌</span>
        <el-pagination
          v-model:current-page="currentPage"
          v-model:page-size="pageSize"
          :page-sizes="[10, 20, 50, 100]"
          :total="total"
          background
          layout="total, sizes, prev, pager, next"
          size="small"
        />
      </div>
    </div>

    <!-- Create / Edit Dialog -->
    <el-dialog
      v-model="dialogVisible"
      :title="dialogIsEdit ? '编辑品牌' : '新建品牌'"
      width="480px"
    >
      <el-form label-position="top">
        <el-form-item label="品牌名称">
          <el-input v-model="dialogName" placeholder="如：马可波罗" />
        </el-form-item>
        <el-form-item label="国家/地区（选填）">
          <el-input v-model="dialogCountry" placeholder="如：中国" />
        </el-form-item>
        <el-form-item label="说明（选填）">
          <el-input v-model="dialogDescription" type="textarea" :rows="2" />
        </el-form-item>
        <el-form-item v-if="dialogIsEdit" label="状态">
          <el-radio-group v-model="dialogStatus">
            <el-radio-button value="active">启用</el-radio-button>
            <el-radio-button value="inactive">停用</el-radio-button>
          </el-radio-group>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="dialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="submitting" @click="handleSubmit">
          {{ dialogIsEdit ? "保存" : "创建" }}
        </el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
</style>
