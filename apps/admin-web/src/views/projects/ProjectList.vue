<script setup lang="ts">
import { computed, onMounted, ref, watch } from "vue";
import { useRoute, useRouter } from "vue-router";
import { useIdentityStore } from "../../stores/identity";
import { useProjectStore } from "../../stores/project";
import type { Project } from "../../projects/project.types";
import { useLocalPagination } from "../../composables/useLocalPagination";
import {
  companyOptions,
  listOrganizations,
  type CompanyOption,
  type OrganizationNode,
} from "../../api/organization";
import { listDesignSuppliers, type DesignSupplierOption } from "../../api/projects";
import { filterCompanyRows, rollupProjectCounts, subtreeIds } from "./companyRows";

const router = useRouter();
const route = useRoute();
const identity = useIdentityStore();
const store = useProjectStore();

const searchKeyword = ref("");
const dialogVisible = ref(false);
const dialogIsEdit = ref(false);
const dialogProjectId = ref("");
const dialogCode = ref("");
const editingDesignSupplierName = ref<string | null>(null);
const submitting = ref(false);
const formError = ref("");
const pageError = ref("");
const successMessage = ref("");
const form = ref({
  name: "",
  address: "",
  companyId: "",
  designSupplierId: "",
});
const companyChoices = ref<CompanyOption[]>([]);
const designSuppliers = ref<DesignSupplierOption[]>([]);
const suppliersLoading = ref(false);
const organizations = ref<OrganizationNode[]>([]);
const companiesLoading = ref(false);
const companyKeyword = ref("");

interface CompanyRow {
  id: string;
  name: string;
  kind: OrganizationNode["kind"] | "unassigned";
  kindLabel: string;
  parentId: string | null;
  parentName: string;
  projectCount: number;
  status: OrganizationNode["status"] | "";
}

const KIND_LABEL: Record<CompanyRow["kind"], string> = {
  headquarters: "总公司",
  branch: "下级公司",
  project: "下级公司",
  unassigned: "未分配",
};

const selectedCompanyId = computed(() => {
  const value = route.query.company;
  return typeof value === "string" ? value : "";
});

const canWrite = computed(() => identity.hasPermission("project:write"));
const isDesignSupplierView = computed(() =>
  identity.roles.includes("design-supplier")
  && !identity.roles.includes("tenant-admin")
  && !identity.roles.includes("platform-admin")
  && !identity.roles.includes("project-ops"),
);
const showProjectTable = computed(
  () => isDesignSupplierView.value || Boolean(selectedCompanyId.value),
);
const selectedCompanyDisabled = computed(() => {
  const id = selectedCompanyId.value;
  if (!id || id === "headquarters" || id === "unassigned") return false;
  return organizations.value.find((node) => node.id === id)?.status === "disabled";
});
const companyLocked = computed(() =>
  !dialogIsEdit.value
  && Boolean(selectedCompanyId.value)
  && selectedCompanyId.value !== "unassigned"
  && !selectedCompanyDisabled.value,
);

function companyKeyOf(project: Project): string {
  if (project.headquarters) return "headquarters";
  if (project.organizationId) return project.organizationId;
  return "unassigned";
}

function companyNameById(id: string): string {
  if (id === "headquarters") {
    return organizations.value.find((node) => node.kind === "headquarters")?.name || "总公司";
  }
  if (id === "unassigned") return "未分配";
  return organizations.value.find((node) => node.id === id)?.name || "";
}

const selectedCompanyName = computed(() => companyNameById(selectedCompanyId.value));

const directoryRows = computed<CompanyRow[]>(() => {
  const counts = new Map<string, number>();
  for (const project of store.projects) {
    const key = companyKeyOf(project);
    counts.set(key, (counts.get(key) || 0) + 1);
  }
  const headquarters = organizations.value.find((node) => node.kind === "headquarters");
  const rows: CompanyRow[] = organizations.value.map((node) => {
    const id = node.kind === "headquarters" ? "headquarters" : node.id;
    const parent = node.parent_id
      ? organizations.value.find((item) => item.id === node.parent_id)
      : node.kind === "branch"
        ? headquarters
        : undefined;
    return {
      id,
      name: node.name,
      kind: node.kind,
      kindLabel: KIND_LABEL[node.kind],
      parentId: parent ? (parent.kind === "headquarters" ? "headquarters" : parent.id) : null,
      parentName: parent?.name || "—",
      projectCount: counts.get(id) || 0,
      status: node.status,
    };
  });
  const unassignedCount = counts.get("unassigned") || 0;
  if (unassignedCount > 0) {
    rows.push({
      id: "unassigned",
      name: "未分配",
      kind: "unassigned",
      kindLabel: KIND_LABEL.unassigned,
      parentId: null,
      parentName: "—",
      projectCount: unassignedCount,
      status: "",
    });
  }
  return rollupProjectCounts(rows);
});

const companyRows = computed(() =>
  orderCompanies(filterCompanyRows(directoryRows.value, companyKeyword.value)),
);

function orderCompanies(rows: CompanyRow[]): CompanyRow[] {
  const byName = (left: CompanyRow, right: CompanyRow) => left.name.localeCompare(right.name, "zh-CN");
  const ordered: CompanyRow[] = [];
  const used = new Set<string>();
  const take = (row: CompanyRow) => {
    if (used.has(row.id)) return;
    used.add(row.id);
    ordered.push(row);
  };
  const takeTree = (row: CompanyRow) => {
    take(row);
    for (const child of rows.filter((item) => item.parentId === row.id).sort(byName)) takeTree(child);
  };
  for (const row of rows.filter((item) => item.kind === "headquarters")) takeTree(row);
  for (const branch of rows.filter((item) => item.kind === "branch").sort(byName)) takeTree(branch);
  for (const row of rows.filter((item) => item.kind === "project").sort(byName)) takeTree(row);
  for (const row of rows.filter((item) => item.kind === "unassigned")) take(row);
  return ordered;
}

const visibleProjects = computed(() => {
  if (isDesignSupplierView.value) return store.projects;
  const companyId = selectedCompanyId.value;
  if (!companyId) return [];
  const ids = subtreeIds(companyId, directoryRows.value);
  return store.projects.filter((project) => ids.has(companyKeyOf(project)));
});

const {
  currentPage: companyPage,
  pageSize: companyPageSize,
  total: companyTotal,
  pagedItems: pagedCompanies,
} = useLocalPagination(companyRows, [companyKeyword]);
const {
  currentPage,
  pageSize,
  total,
  pagedItems: pagedProjects,
} = useLocalPagination(visibleProjects, [searchKeyword, selectedCompanyId]);

const dialogCompanyOptions = computed(() => {
  const options = [...companyChoices.value];
  const id = form.value.companyId;
  if (id && !options.some((option) => option.value === id)) {
    const node = organizations.value.find((item) => item.id === id);
    const name = companyNameById(id) || id;
    const label = node?.status === "disabled" ? `${name}（已停用）` : name;
    options.unshift({ value: id, label });
  }
  return options;
});

function resetForm() {
  form.value = {
    name: "",
    address: "",
    companyId: "",
    designSupplierId: "",
  };
  editingDesignSupplierName.value = null;
  formError.value = "";
}

interface DesignSupplierChoice {
  id: string;
  label: string;
}

const designSupplierOptions = computed<DesignSupplierChoice[]>(() => {
  const options: DesignSupplierChoice[] = designSuppliers.value.map((option) => ({
    id: option.id,
    label: option.name,
  }));
  const id = form.value.designSupplierId;
  if (id && !options.some((option) => option.id === id)) {
    const currentName =
      editingDesignSupplierName.value
      ?? store.projects.find((project) => project.designSupplierId === id)?.designSupplierName
      ?? null;
    options.unshift({
      id,
      label: currentName ? `${currentName}（已停用）` : "已删除的设计供应商",
    });
  }
  return options;
});

async function loadDesignSuppliers() {
  suppliersLoading.value = true;
  try {
    designSuppliers.value = await listDesignSuppliers();
  } catch (error) {
    formError.value = error instanceof Error ? error.message : "设计供应商加载失败";
  } finally {
    suppliersLoading.value = false;
  }
}

async function openCreate() {
  pageError.value = "";
  dialogIsEdit.value = false;
  dialogProjectId.value = "";
  resetForm();
  if (
    selectedCompanyId.value
    && selectedCompanyId.value !== "unassigned"
    && !selectedCompanyDisabled.value
  ) {
    form.value.companyId = selectedCompanyId.value;
  }
  try {
    dialogCode.value = await store.previewNextCode();
  } catch (error) {
    pageError.value = error instanceof Error ? error.message : "获取项目编号失败";
    return;
  }
  dialogVisible.value = true;
  await loadDesignSuppliers();
}

async function openEdit(project: Project) {
  dialogIsEdit.value = true;
  dialogProjectId.value = project.id;
  dialogCode.value = project.code;
  editingDesignSupplierName.value = project.designSupplierName;
  form.value = {
    name: project.name,
    address: project.address,
    companyId: project.headquarters ? "headquarters" : project.organizationId || "",
    designSupplierId: project.designSupplierId || "",
  };
  formError.value = "";
  dialogVisible.value = true;
  await loadDesignSuppliers();
}

async function openEditById(id: string) {
  await store.loadProject(id);
  if (store.currentProject) await openEdit(store.currentProject);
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
  if (submitting.value) return;
  successMessage.value = "";
  formError.value = "";
  if (!validateForm()) return;
  submitting.value = true;
  try {
    const designSupplierId = form.value.designSupplierId || null;
    if (dialogIsEdit.value) {
      await store.updateProject(dialogProjectId.value, {
        name: form.value.name.trim(),
        address: form.value.address.trim(),
        designSupplierId,
        ...companyFields(),
      });
    } else {
      await store.createProject({
        code: dialogCode.value.trim(),
        name: form.value.name.trim(),
        address: form.value.address.trim(),
        designSupplierId,
        ...companyFields(),
      });
    }
    dialogVisible.value = false;
    searchKeyword.value = "";
    successMessage.value = dialogIsEdit.value ? "项目已更新" : "项目已创建";
  } catch (err) {
    formError.value = err instanceof Error ? err.message : "保存项目失败";
  } finally {
    submitting.value = false;
  }
}

async function search() {
  await store.loadProjects(searchKeyword.value);
}

async function resetSearch() {
  searchKeyword.value = "";
  await store.loadProjects("");
}

function projectQuery() {
  return selectedCompanyId.value ? { company: selectedCompanyId.value } : {};
}

function goDetail(project: Project) {
  router.push({
    path: `/supply/projects/${encodeURIComponent(project.id)}`,
    query: projectQuery(),
  });
}

async function openCompany(id: string) {
  companyKeyword.value = "";
  searchKeyword.value = "";
  if (store.keyword) await store.loadProjects("");
  await router.push({ path: "/supply/projects", query: { company: id } });
}

watch(selectedCompanyId, async (id) => {
  if (id) return;
  searchKeyword.value = "";
  if (store.keyword) await store.loadProjects("");
});

onMounted(async () => {
  companiesLoading.value = true;
  try {
    await store.loadProjects();
    if (identity.tenantId && !isDesignSupplierView.value) {
      const tree = await listOrganizations(identity.tenantId);
      organizations.value = tree.nodes;
      companyChoices.value = companyOptions(tree);
    }
  } catch (error) {
    pageError.value = error instanceof Error ? error.message : "所属公司加载失败";
  } finally {
    companiesLoading.value = false;
  }
  const editId = route.query.edit;
  if (canWrite.value && typeof editId === "string" && selectedCompanyId.value) {
    await openEditById(editId);
  }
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
      v-if="pageError"
      :title="pageError"
      type="error"
      show-icon
      @close="pageError = ''"
    />
    <el-alert
      v-if="successMessage"
      :title="successMessage"
      type="success"
      show-icon
      @close="successMessage = ''"
    />

    <div v-if="!showProjectTable" class="content-panel">
      <div class="filter-bar">
        <el-input
          v-model="companyKeyword"
          placeholder="搜索公司名称"
          clearable
          style="width: 300px"
        />
      </div>
    </div>

    <div v-if="!showProjectTable" class="content-panel">
      <el-table
        :data="pagedCompanies"
        v-loading="companiesLoading || store.listLoading"
        class="data-table"
        empty-text="暂无公司"
        style="width: 100%"
      >
        <el-table-column prop="name" label="公司名称" min-width="220">
          <template #default="{ row }">
            <el-button link type="primary" @click="openCompany(row.id)">{{ row.name }}</el-button>
          </template>
        </el-table-column>
        <el-table-column prop="kindLabel" label="类型" width="120" />
        <el-table-column prop="parentName" label="上级公司" min-width="180" />
        <el-table-column prop="projectCount" label="项目数" width="100" />
        <el-table-column label="状态" width="100">
          <template #default="{ row }">
            <span v-if="row.status" class="status-tag" :class="row.status === 'active' ? 'success' : 'closed'">
              {{ row.status === "active" ? "正常" : "停用" }}
            </span>
            <span v-else>—</span>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="120" fixed="right">
          <template #default="{ row }">
            <el-button link type="primary" size="small" @click="openCompany(row.id)">查看项目</el-button>
          </template>
        </el-table-column>
      </el-table>
      <div v-if="companyTotal > 0" class="table-footer">
        <span class="footer-total">共 {{ companyTotal }} 条</span>
        <el-pagination
          v-model:current-page="companyPage"
          v-model:page-size="companyPageSize"
          :page-sizes="[10, 20, 50, 100]"
          :total="companyTotal"
          background
          layout="total, sizes, prev, pager, next"
          size="small"
        />
      </div>
    </div>

    <div v-else class="content-panel">
      <div class="filter-bar">
        <span v-if="selectedCompanyName" class="company-context">{{ selectedCompanyName }}</span>
        <el-input
          v-model="searchKeyword"
          placeholder="搜索项目编号、名称、地址或设计供应商"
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

    <div v-if="showProjectTable" class="content-panel">
      <el-table :data="pagedProjects" v-loading="store.listLoading" class="data-table" empty-text="暂无匹配项目" style="width: 100%">
        <el-table-column prop="code" label="项目编号" width="210">
          <template #default="{ row }"><span class="code-text">{{ row.code }}</span></template>
        </el-table-column>
        <el-table-column prop="name" label="项目名称" min-width="220" />
        <el-table-column label="所属公司" min-width="160">
          <template #default="{ row }">{{ row.organizationName || "未分配" }}</template>
        </el-table-column>
        <el-table-column label="项目地址" min-width="220">
          <template #default="{ row }">{{ row.address || "-" }}</template>
        </el-table-column>
        <el-table-column label="设计供应商" min-width="160">
          <template #default="{ row }">{{ row.designSupplierName || "—" }}</template>
        </el-table-column>
        <el-table-column label="操作" width="130" fixed="right">
          <template #default="{ row }">
            <el-button link type="primary" size="small" @click="goDetail(row)">详情</el-button>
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
          <el-input v-model="dialogCode" :disabled="dialogIsEdit" maxlength="64" placeholder="请输入项目编号" />
          <div class="field-hint">
            {{ dialogIsEdit ? "项目编号创建后不可修改。" : "系统自动生成，可手动修改。" }}
          </div>
        </el-form-item>
        <el-form-item label="项目名称" required>
          <el-input v-model="form.name" maxlength="128" placeholder="请输入项目名称" />
        </el-form-item>
        <el-form-item label="所属公司" required>
          <el-select v-model="form.companyId" placeholder="请选择所属公司" :disabled="companyLocked" style="width: 100%">
            <el-option v-for="option in dialogCompanyOptions" :key="option.value" :label="option.label" :value="option.value" />
          </el-select>
        </el-form-item>
        <el-form-item label="项目地址（选填）">
          <el-input v-model="form.address" maxlength="255" placeholder="请输入项目地址" />
        </el-form-item>
        <el-form-item label="设计供应商（选填）">
          <el-select
            v-model="form.designSupplierId"
            clearable
            filterable
            placeholder="请选择设计供应商"
            style="width: 100%"
            :loading="suppliersLoading"
            data-field="design-supplier"
          >
            <el-option
              v-for="option in designSupplierOptions"
              :key="option.id"
              :label="option.label"
              :value="option.id"
            />
          </el-select>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button :disabled="submitting" @click="dialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="submitting" @click="submit">保存</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.create-button { margin-left: auto; }
.company-context { color: var(--color-text-primary); font-weight: 600; }
.form-error { margin-bottom: 14px; }
.field-hint { margin-top: 6px; color: var(--color-text-muted); font-size: 12px; line-height: 1.4; }
</style>
