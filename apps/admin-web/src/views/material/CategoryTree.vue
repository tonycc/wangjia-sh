<script setup lang="ts">
import { ref, onMounted } from "vue";
import { ElMessageBox } from "element-plus";
import { useMaterialStore } from "../../stores/material";
import { getErrorMessage } from "../../api/client";
import type { CategoryItem } from "../../api/material";

const store = useMaterialStore();
const errorMsg = ref("");

// Dialog state
const dialogVisible = ref(false);
const dialogIsEdit = ref(false);
const dialogId = ref("");
const dialogCode = ref("");
const dialogName = ref("");
const dialogParentId = ref("");
const dialogSortOrder = ref(0);

function openCreate(parent?: CategoryItem) {
  dialogIsEdit.value = false;
  dialogId.value = "";
  dialogCode.value = "";
  dialogName.value = "";
  dialogParentId.value = parent?.id || "";
  dialogSortOrder.value = 0;
  dialogVisible.value = true;
}

function openEdit(row: CategoryItem) {
  dialogIsEdit.value = true;
  dialogId.value = row.id;
  dialogCode.value = row.code;
  dialogName.value = row.name;
  dialogParentId.value = row.parent_id || "";
  dialogSortOrder.value = row.sort_order;
  dialogVisible.value = true;
}

async function handleSubmit() {
  errorMsg.value = "";
  try {
    if (dialogIsEdit.value) {
      await store.editCategory(dialogId.value, {
        name: dialogName.value || undefined,
        sort_order: dialogSortOrder.value,
      });
    } else {
      await store.addCategory({
        code: dialogCode.value,
        name: dialogName.value,
        parent_id: dialogParentId.value || undefined,
        sort_order: dialogSortOrder.value,
      });
    }
    dialogVisible.value = false;
  } catch (err) {
    errorMsg.value = getErrorMessage(err);
  }
}

async function handleDelete(row: CategoryItem) {
  try {
    await ElMessageBox.confirm(
      `确定要删除类目「${row.name}」吗？若存在子类目，请先删除子类目。`,
      "删除类目",
      { confirmButtonText: "确定", cancelButtonText: "取消", type: "warning" },
    );
  } catch {
    return;
  }
  errorMsg.value = "";
  try {
    await store.removeCategory(row.id);
  } catch (err) {
    errorMsg.value = getErrorMessage(err);
  }
}

function findParentName(parentId: string): string {
  function walk(nodes: CategoryItem[]): string | null {
    for (const n of nodes) {
      if (n.id === parentId) return n.name;
      if (n.children.length > 0) {
        const r = walk(n.children);
        if (r) return r;
      }
    }
    return null;
  }
  return walk(store.categoryTree) || "顶级";
}

function flattenTree(nodes: CategoryItem[], depth = 0): (CategoryItem & { depth: number })[] {
  const result: (CategoryItem & { depth: number })[] = [];
  for (const n of nodes) {
    result.push({ ...n, depth });
    if (n.children && n.children.length > 0) {
      result.push(...flattenTree(n.children, depth + 1));
    }
  }
  return result;
}

onMounted(async () => {
  try {
    await store.loadCategories();
  } catch (err) {
    errorMsg.value = getErrorMessage(err);
  }
});
</script>

<template>
  <div class="category-page">
    <div class="ops-toolbar">
      <div>
        <h2 class="page-title">类目管理</h2>
        <p class="page-subtitle">管理材料类目层级结构</p>
      </div>
      <el-button type="primary" @click="openCreate()">新建类目</el-button>
    </div>

    <el-alert
      v-if="errorMsg"
      :title="errorMsg"
      type="error"
      show-icon
      @close="errorMsg = ''"
    />

    <div class="content-panel">
      <el-table
        :data="flattenTree(store.categoryTree)"
        v-loading="store.categoriesLoading"
        row-key="id"
        style="width: 100%"
        default-expand-all
      >
        <el-table-column label="类目名称" min-width="200">
          <template #default="{ row }">
            <span :style="{ paddingLeft: row.depth * 20 + 'px' }">
              <template v-if="row.depth > 0">- </template>{{ row.name }}
            </span>
          </template>
        </el-table-column>
        <el-table-column prop="code" label="Code" width="140">
          <template #default="{ row }">
            <span class="code-text">{{ row.code }}</span>
          </template>
        </el-table-column>
        <el-table-column prop="sort_order" label="排序" width="80" />
        <el-table-column label="子类目数" width="90">
          <template #default="{ row }">{{ row.children.length }}</template>
        </el-table-column>
        <el-table-column label="操作" width="180">
          <template #default="{ row }">
            <el-button size="small" text @click="openEdit(row)">编辑</el-button>
            <el-button size="small" text @click="openCreate(row)">添加子类目</el-button>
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
      :title="dialogIsEdit ? '编辑类目' : '新建类目'"
      width="480px"
    >
      <el-form label-position="top">
        <el-form-item label="类目 Code" v-if="!dialogIsEdit">
          <el-input v-model="dialogCode" placeholder="如：floor_tile" />
        </el-form-item>
        <el-form-item label="名称">
          <el-input v-model="dialogName" placeholder="如：地砖" />
        </el-form-item>
        <el-form-item label="父级类目">
          <el-select
            v-model="dialogParentId"
            placeholder="顶级（无）"
            clearable
            :disabled="dialogIsEdit"
            style="width: 100%"
          >
            <el-option
              v-for="item in flattenTree(store.categoryTree)"
              :key="item.id"
              :label="item.name"
              :value="item.id"
            />
          </el-select>
        </el-form-item>
        <el-form-item label="排序">
          <el-input-number v-model="dialogSortOrder" :min="0" style="width: 100%" />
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
.category-page {
  display: flex;
  flex-direction: column;
  gap: 18px;
}
</style>
