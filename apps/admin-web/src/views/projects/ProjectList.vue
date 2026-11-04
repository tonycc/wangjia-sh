<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import { useRoute, useRouter } from "vue-router";
import { useIdentityStore } from "../../stores/identity";
import { useProjectStore } from "../../stores/project";
import type { Project } from "../../projects/project.types";
import { useLocalPagination } from "../../composables/useLocalPagination";
import { companyOptions, listOrganizations, type CompanyOption } from "../../api/organization";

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
  companyId: "",
});
const companyChoices = ref<CompanyOption[]>([]);

const canWrite = computed(() => identity.hasPermission("project:write"));
const {
  currentPage,
  pageSize,
  total,
  pagedItems: pagedProjects,
} = useLocalPagination(computed(() => store.projects), [searchKeyword]);

function resetForm() {
  form.value = {
    name: "",
    clientName: "",
    address: "",
    designerName: "",
    phone: "",
    remark: "",
    companyId: "",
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
    companyId: project.headquarters ? "headquarters" : project.organizationId || "",
  };
  formError.value = "";
  dialogVisible.value = true;
}

async function openEditById(id: string) {
  await store.loadProject(id);
  if (store.currentProject) openEdit(store.currentProject);
}

function validateForm(): boolean {
  if (!dialogCode.value.trim()) {
    formError.value = "请填写项目编号";
    return false;
  }
  if (!form.value.name.trim()) {
    formError.value = "请填写项目名称";
    return false;
  }
  if (form.value.phone && !/^1\d{10}$/.test(form.value.phone)) {
    formError.value = "请输入正确的联系电话";
    return false;
  }
  if (!form.value.companyId) {
    formError.value = "请选择所属公司";
    return false;
  }
  return true;
}

function companyFields() {
  return {
    headquarters: form.value.companyId === "headquarters",
    organizationId: form.value.companyId === "headquarters" ? null : form.value.companyId,
  };
}

async function submit() {
  successMessage.value = "";
  formError.value = "";
  if (!validateForm()) return;
  try {
    if (dialogIsEdit.value) {
      await store.updateProject(dialogProjectId.value, { ...form.value, ...companyFields() });
    } else {
      await store.createProject({
        code: dialogCode.value,
        name: form.value.name,
        address: form.value.address,
        ...companyFields(),
      });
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

function goProductLibrary(project: Project) {
  router.push(`/supply/projects/${encodeURIComponent(project.id)}/products`);
}

onMounted(async () => {
  await store.loadProjects();
  if (identity.tenantId) {
    try {
      companyChoices.value = companyOptions(await listOrganizations(identity.tenantId));
    } catch (error) {
      formError.value = error instanceof Error ? error.message : "所属公司加载失败";
    }
  }
  const editId = route.query.edit;
  if (canWrite.value && typeof editId === "string") await openEditById(editId);
});
</script>

<template>
  <div class="ops-page">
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
          placeholder="搜索项目编号、项目名称或项目地址"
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
      <el-table :data="pagedProjects" v-loading="store.listLoading" class="data-table" empty-text="暂无匹配项目" style="width: 100%">
        <el-table-column prop="code" label="项目编号" width="210">
          <template #default="{ row }"><span class="code-text">{{ row.code }}</span></template>
        </el-table-column>
        <el-table-column prop="name" label="项目名称" min-width="220" />
        <el-table-column label="所属公司" min-width="160">
          <template #default="{ row }">{{ row.organizationName || "未分配" }}</template>
        </el-table-column>
        <el-table-column label="项目地址" min-width="280">
          <template #default="{ row }">{{ row.address || "-" }}</template>
        </el-table-column>
        <el-table-column label="操作" width="190" fixed="right">
          <template #default="{ row }">
            <el-button link type="primary" size="small" @click="goDetail(row)">详情</el-button>
            <el-button
              link
              type="primary"
              size="small"
              data-action="project-products"
              @click="goProductLibrary(row)"
            >
              产品库
            </el-button>
            <el-button v-if="canWrite" link type="primary" size="small" @click="openEdit(row)">编辑</el-button>
          </template>
        </el-table-column>
      </el-table>
      <div v-if="total > 0" class="table-footer">
        <span class="footer-total">共 {{ total }} 条</span>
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

    <el-dialog v-model="dialogVisible" :title="dialogIsEdit ? '编辑项目' : '新建项目'" width="480px">
      <el-alert
        v-if="formError"
        :title="formError"
        type="error"
        show-icon
        :closable="false"
        class="form-error"
      />
      <el-form label-position="top">
        <el-form-item label="项目编号" required>
          <el-input v-model="dialogCode" :disabled="dialogIsEdit" placeholder="请输入项目编号" />
          <div class="field-hint">
            {{ dialogIsEdit ? "项目编号创建后不可修改。" : "系统自动生成，可手动修改。" }}
          </div>
        </el-form-item>
        <el-form-item label="项目名称" required>
          <el-input v-model="form.name" placeholder="请输入项目名称" />
        </el-form-item>
        <el-form-item label="所属公司" required>
          <el-select v-model="form.companyId" placeholder="请选择所属公司" style="width: 100%">
            <el-option v-for="option in companyChoices" :key="option.value" :label="option.label" :value="option.value" />
          </el-select>
        </el-form-item>
        <el-form-item v-if="dialogIsEdit" label="客户名称（选填）">
          <el-input v-model="form.clientName" placeholder="请输入客户或业主名称" />
        </el-form-item>
        <el-form-item label="项目地址（选填）">
          <el-input v-model="form.address" placeholder="请输入项目地址" />
        </el-form-item>
        <el-form-item v-if="dialogIsEdit" label="负责设计师（选填）">
          <el-input v-model="form.designerName" placeholder="请输入设计师姓名" />
        </el-form-item>
        <el-form-item v-if="dialogIsEdit" label="联系电话（选填）">
          <el-input v-model="form.phone" placeholder="请输入 11 位手机号码" />
        </el-form-item>
        <el-form-item v-if="dialogIsEdit" label="备注（选填）">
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
.create-button { margin-left: auto; }
.form-error { margin-bottom: 14px; }
.field-hint { margin-top: 6px; color: var(--color-text-muted); font-size: 12px; line-height: 1.4; }
</style>
