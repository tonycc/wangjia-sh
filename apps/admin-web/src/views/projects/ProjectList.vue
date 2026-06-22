<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import { useRoute, useRouter } from "vue-router";
import { useIdentityStore } from "../../stores/identity";
import { useProjectStore } from "../../stores/project";
import type { Project } from "../../projects/project.types";

const router = useRouter();
const route = useRoute();
const identity = useIdentityStore();
const store = useProjectStore();

const searchKeyword = ref("");
const dialogVisible = ref(false);
const dialogIsEdit = ref(false);
const dialogProjectId = ref("");
const dialogCode = ref("");
const formError = ref("");
const successMessage = ref("");
const form = ref({
  name: "",
  clientName: "",
  address: "",
  designerName: "",
  phone: "",
  remark: "",
});

const canWrite = computed(() => identity.hasPermission("quantity:write"));

function resetForm() {
  form.value = {
    name: "",
    clientName: "",
    address: "",
    designerName: "",
    phone: "",
    remark: "",
  };
  formError.value = "";
}

async function openCreate() {
  dialogIsEdit.value = false;
  dialogProjectId.value = "";
  resetForm();
  dialogCode.value = await store.previewNextCode();
  dialogVisible.value = true;
}

function openEdit(project: Project) {
  dialogIsEdit.value = true;
  dialogProjectId.value = project.id;
  dialogCode.value = project.code;
  form.value = {
    name: project.name,
    clientName: project.clientName,
    address: project.address,
    designerName: project.designerName,
    phone: project.phone,
    remark: project.remark,
  };
  formError.value = "";
  dialogVisible.value = true;
}

async function openEditById(id: string) {
  await store.loadProject(id);
  if (store.currentProject) openEdit(store.currentProject);
}

function validateForm(): boolean {
  if (!form.value.name.trim()) {
    formError.value = "请填写项目名称";
    return false;
  }
  if (form.value.phone && !/^1\d{10}$/.test(form.value.phone)) {
    formError.value = "请输入正确的联系电话";
    return false;
  }
  return true;
}

async function submit() {
  successMessage.value = "";
  formError.value = "";
  if (!validateForm()) return;
  try {
    if (dialogIsEdit.value) {
      await store.updateProject(dialogProjectId.value, form.value);
    } else {
      await store.createProject(form.value);
    }
    dialogVisible.value = false;
    searchKeyword.value = "";
    successMessage.value = "已更新本次会话中的项目数据";
  } catch (err) {
    formError.value = err instanceof Error ? err.message : "保存项目失败";
  }
}

async function search() {
  await store.loadProjects(searchKeyword.value);
}

async function resetSearch() {
  searchKeyword.value = "";
  await store.loadProjects("");
}

function goDetail(project: Project) {
  router.push(`/supply/projects/${encodeURIComponent(project.id)}`);
}

onMounted(async () => {
  await store.loadProjects();
  const editId = route.query.edit;
  if (canWrite.value && typeof editId === "string") await openEditById(editId);
});
</script>

<template>
  <div class="project-list-page">
    <el-alert
      v-if="store.error"
      :title="store.error"
      type="error"
      show-icon
      @close="store.error = ''"
    />
    <el-alert
      v-if="successMessage"
      :title="successMessage"
      type="success"
      show-icon
      @close="successMessage = ''"
    />

    <div class="content-panel">
      <div class="filter-bar">
        <el-input
          v-model="searchKeyword"
          placeholder="搜索项目编号、项目名称或客户名称"
          clearable
          style="width: 300px"
          @keyup.enter="search"
        />
        <el-button type="primary" @click="search">搜索</el-button>
        <el-button @click="resetSearch">重置</el-button>
        <el-button v-if="canWrite" class="create-button" type="primary" @click="openCreate">
          新建项目
        </el-button>
      </div>
    </div>

    <div class="content-panel">
      <el-table :data="store.projects" v-loading="store.listLoading" style="width: 100%">
        <el-table-column prop="code" label="项目编号" width="180">
          <template #default="{ row }"><span class="code-text">{{ row.code }}</span></template>
        </el-table-column>
        <el-table-column prop="name" label="项目名称" min-width="170" />
        <el-table-column label="客户" width="130">
          <template #default="{ row }">{{ row.clientName || "-" }}</template>
        </el-table-column>
        <el-table-column label="项目地址" min-width="220">
          <template #default="{ row }">{{ row.address || "-" }}</template>
        </el-table-column>
        <el-table-column label="负责设计师" width="130">
          <template #default="{ row }">{{ row.designerName || "-" }}</template>
        </el-table-column>
        <el-table-column prop="createdAt" label="创建时间" width="170" />
        <el-table-column label="操作" width="150" fixed="right">
          <template #default="{ row }">
            <el-button text size="small" @click="goDetail(row)">详情</el-button>
            <el-button v-if="canWrite" text size="small" type="primary" @click="openEdit(row)">
              编辑
            </el-button>
          </template>
        </el-table-column>
      </el-table>

      <el-empty v-if="store.projects.length === 0 && !store.listLoading" description="暂无匹配项目" />
    </div>

    <el-dialog v-model="dialogVisible" :title="dialogIsEdit ? '编辑项目' : '新建项目'" width="560px">
      <el-alert
        v-if="formError"
        :title="formError"
        type="error"
        show-icon
        :closable="false"
        class="form-error"
      />
      <el-form label-position="top">
        <el-form-item label="项目编号">
          <el-input v-model="dialogCode" disabled />
          <div class="field-hint">本期为模拟编号；接入真实 API 后将由服务端生成。</div>
        </el-form-item>
        <el-form-item label="项目名称" required>
          <el-input v-model="form.name" placeholder="请输入项目名称" />
        </el-form-item>
        <el-form-item label="客户名称（选填）">
          <el-input v-model="form.clientName" placeholder="请输入客户或业主名称" />
        </el-form-item>
        <el-form-item label="项目地址（选填）">
          <el-input v-model="form.address" placeholder="请输入项目地址" />
        </el-form-item>
        <el-form-item label="负责设计师（选填）">
          <el-input v-model="form.designerName" placeholder="请输入设计师姓名" />
        </el-form-item>
        <el-form-item label="联系电话（选填）">
          <el-input v-model="form.phone" placeholder="请输入 11 位手机号码" />
        </el-form-item>
        <el-form-item label="备注（选填）">
          <el-input v-model="form.remark" type="textarea" :rows="3" placeholder="请输入补充说明" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="dialogVisible = false">取消</el-button>
        <el-button type="primary" @click="submit">保存</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.project-list-page { display: flex; flex-direction: column; gap: 18px; }
.filter-bar { display: flex; align-items: center; gap: 10px; }
.create-button { margin-left: auto; }
.form-error { margin-bottom: 14px; }
.field-hint { margin-top: 6px; color: var(--color-text-muted); font-size: 12px; line-height: 1.4; }
</style>
