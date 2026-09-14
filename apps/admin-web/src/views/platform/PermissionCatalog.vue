<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import {
  getErrorMessage,
  listPermissionCatalog,
  listTenantPermissions,
  listTenantRoles,
  type PermissionCatalogItem,
} from "../../api/client";
import { useIdentityStore } from "../../stores/identity";
import { useLocalPagination } from "../../composables/useLocalPagination";

interface PermissionCatalogRow extends PermissionCatalogItem {
  custom_roles: string[];
}

const VISIBLE_ROLE_LIMIT = 2;
const loading = ref(false);
const identity = useIdentityStore();
const errorMsg = ref("");
const permissions = ref<PermissionCatalogRow[]>([]);
const keyword = ref("");
const scopeFilter = ref("");
const categoryFilter = ref("");
const assignableFilter = ref("");
const isPlatform = computed(() => identity.subjectScope === "platform");

const categoryOptions = computed(() => {
  const categories = new Map<string, { value: string; label: string; order: number }>();
  for (const permission of permissions.value) {
    if (!categories.has(permission.category)) {
      categories.set(permission.category, {
        value: permission.category,
        label: permission.category_name,
        order: permission.category_order,
      });
    }
  }
  return [...categories.values()].sort(
    (left, right) => left.order - right.order || left.label.localeCompare(right.label),
  );
});

const filteredPermissions = computed(() => {
  const query = keyword.value.trim().toLowerCase();
  return permissions.value.filter((permission) => {
    if (scopeFilter.value && permission.scope !== scopeFilter.value) return false;
    if (categoryFilter.value && permission.category !== categoryFilter.value) return false;
    if (
      assignableFilter.value
      && String(permission.assignable) !== assignableFilter.value
    ) return false;
    if (!query) return true;
    return [
      permission.code,
      permission.description ?? "",
      permission.category_name,
      ...permission.system_roles,
      ...permission.custom_roles,
    ].some((value) => value.toLowerCase().includes(query));
  });
});
const {
  currentPage,
  pageSize,
  total,
  pagedItems: pagedPermissions,
} = useLocalPagination(
  filteredPermissions,
  [keyword, scopeFilter, categoryFilter, assignableFilter],
);

const assignableCount = computed(
  () => permissions.value.filter((permission) => permission.assignable).length,
);
const systemPermissionCount = computed(
  () => permissions.value.filter((permission) => !permission.assignable).length,
);
const usedPermissionCount = computed(
  () => permissions.value.filter(
    (permission) => permission.system_roles.length || permission.custom_role_count,
  ).length,
);

async function load() {
  loading.value = true;
  errorMsg.value = "";
  try {
    if (isPlatform.value) {
      const response = await listPermissionCatalog();
      permissions.value = response.permissions.map((permission) => ({
        ...permission,
        custom_roles: [],
      }));
    } else {
      const tenantId = identity.tenantId;
      if (!tenantId) throw new Error("当前租户信息不可用");
      const [permissionResponse, roleResponse] = await Promise.all([
        listTenantPermissions(tenantId),
        listTenantRoles(tenantId),
      ]);
      permissions.value = permissionResponse.permissions.map((permission) => {
        const relatedRoles = roleResponse.roles.filter(
          (role) => role.permissions.includes(permission.code),
        );
        const systemRoles = relatedRoles
          .filter((role) => role.is_system)
          .map((role) => role.name)
          .sort((left, right) => left.localeCompare(right));
        const customRoles = relatedRoles
          .filter((role) => !role.is_system)
          .map((role) => role.name)
          .sort((left, right) => left.localeCompare(right));
        return {
          ...permission,
          status: "active" as const,
          assignable: true,
          system_roles: systemRoles,
          custom_roles: customRoles,
          custom_role_count: customRoles.length,
        };
      });
    }
  } catch (error) {
    errorMsg.value = getErrorMessage(error, "权限目录加载失败");
  } finally {
    loading.value = false;
  }
}

function resetFilters() {
  keyword.value = "";
  scopeFilter.value = "";
  categoryFilter.value = "";
  assignableFilter.value = "";
}

function assignabilityLabel(permission: PermissionCatalogItem) {
  if (permission.assignable) return "角色可分配";
  return permission.scope === "platform" ? "平台权限" : "系统管理权限";
}

function visibleRoles(roles: string[]) {
  return roles.slice(0, VISIBLE_ROLE_LIMIT);
}

function hiddenRoleCount(roles: string[]) {
  return Math.max(roles.length - VISIBLE_ROLE_LIMIT, 0);
}

onMounted(load);
</script>

<template>
  <div class="ops-page">
    <div class="page-heading">
      <div>
        <h2 class="page-title">权限目录</h2>
        <p class="page-subtitle">
          {{ isPlatform
            ? "查看系统已注册权限及其角色使用情况；权限 Code 由代码注册，不在此页面修改。"
            : "查看当前租户可分配给自定义角色的权限及角色引用情况。" }}
        </p>
      </div>
      <el-button :loading="loading" @click="load">刷新</el-button>
    </div>

    <el-alert
      v-if="errorMsg"
      :title="errorMsg"
      type="error"
      show-icon
      @close="errorMsg = ''"
    />

    <div class="metric-grid">
      <div class="metric-card">
        <div class="metric-label">权限总数</div>
        <div class="metric-value">{{ permissions.length }}</div>
      </div>
      <div class="metric-card">
        <div class="metric-label">角色可分配</div>
        <div class="metric-value">{{ assignableCount }}</div>
      </div>
      <div class="metric-card">
        <div class="metric-label">{{ isPlatform ? "系统管理权限" : "权限分类" }}</div>
        <div class="metric-value">
          {{ isPlatform ? systemPermissionCount : categoryOptions.length }}
        </div>
      </div>
      <div class="metric-card">
        <div class="metric-label">已被角色使用</div>
        <div class="metric-value">{{ usedPermissionCount }}</div>
      </div>
    </div>

    <section class="content-panel filter-panel">
      <div class="filter-bar">
        <el-input
          v-model="keyword"
          clearable
          placeholder="搜索权限名称或 Code"
          style="width: 260px"
        />
        <el-select
          v-if="isPlatform"
          v-model="scopeFilter"
          clearable
          placeholder="全部范围"
          style="width: 140px"
        >
          <el-option label="平台" value="platform" />
          <el-option label="租户" value="tenant" />
        </el-select>
        <el-select v-model="categoryFilter" clearable placeholder="全部分类" style="width: 160px">
          <el-option
            v-for="option in categoryOptions"
            :key="option.value"
            :label="option.label"
            :value="option.value"
          />
        </el-select>
        <el-select
          v-model="assignableFilter"
          clearable
          placeholder="全部分配类型"
          style="width: 160px"
        >
          <el-option label="角色可分配" value="true" />
          <el-option label="系统管理权限" value="false" />
        </el-select>
        <el-button @click="resetFilters">重置</el-button>
      </div>
    </section>

    <section class="content-panel">
      <el-table
        :data="pagedPermissions"
        v-loading="loading"
        class="data-table"
        size="small"
        empty-text="暂无权限"
        style="width: 100%"
      >
        <el-table-column label="权限 Code" min-width="210">
          <template #default="{ row }">
            <span class="code-text">{{ row.code }}</span>
          </template>
        </el-table-column>
        <el-table-column label="说明" min-width="220">
          <template #default="{ row }">
            <span class="permission-description">{{ row.description || "—" }}</span>
          </template>
        </el-table-column>
        <el-table-column label="分类" width="120">
          <template #default="{ row }">{{ row.category_name }}</template>
        </el-table-column>
        <el-table-column label="范围" width="90">
          <template #default="{ row }">
            <el-tag size="small" :type="row.scope === 'platform' ? 'warning' : 'info'">
              {{ row.scope === "platform" ? "平台" : "租户" }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="分配类型" width="130">
          <template #default="{ row }">
            <el-tag size="small" :type="row.assignable ? 'success' : 'info'">
              {{ assignabilityLabel(row) }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="系统角色引用" min-width="150">
          <template #default="{ row }">
            <span v-if="isPlatform" class="role-reference-count system-role-count">
              {{ row.system_roles.length }}
            </span>
            <template v-else>
              <div v-if="row.system_roles.length" class="role-tags">
                <el-tag
                  v-for="role in visibleRoles(row.system_roles)"
                  :key="role"
                  size="small"
                >
                  {{ role }}
                </el-tag>
                <el-tooltip
                  v-if="hiddenRoleCount(row.system_roles)"
                  :content="row.system_roles.join('、')"
                  placement="top"
                >
                  <el-tag size="small" type="info">
                    +{{ hiddenRoleCount(row.system_roles) }}
                  </el-tag>
                </el-tooltip>
              </div>
              <span v-else class="muted">—</span>
            </template>
          </template>
        </el-table-column>
        <el-table-column label="自定义角色引用" min-width="150">
          <template #default="{ row }">
            <span v-if="isPlatform" class="role-reference-count custom-role-count">
              {{ row.custom_role_count }}
            </span>
            <template v-else>
              <div v-if="row.custom_roles.length" class="role-tags">
                <el-tag
                  v-for="role in visibleRoles(row.custom_roles)"
                  :key="role"
                  size="small"
                >
                  {{ role }}
                </el-tag>
                <el-tooltip
                  v-if="hiddenRoleCount(row.custom_roles)"
                  :content="row.custom_roles.join('、')"
                  placement="top"
                >
                  <el-tag size="small" type="info">
                    +{{ hiddenRoleCount(row.custom_roles) }}
                  </el-tag>
                </el-tooltip>
              </div>
              <span v-else class="muted">—</span>
            </template>
          </template>
        </el-table-column>
        <el-table-column label="状态" width="90">
          <template #default="{ row }">
            <el-tag size="small" :type="row.status === 'active' ? 'success' : 'info'">
              {{ row.status === "active" ? "有效" : "已停用" }}
            </el-tag>
          </template>
        </el-table-column>
      </el-table>
      <div class="table-footer">
        <span class="footer-total">共 {{ total }} 项权限</span>
        <el-pagination
          v-if="total > 0"
          v-model:current-page="currentPage"
          v-model:page-size="pageSize"
          :page-sizes="[10, 20, 50, 100]"
          :total="total"
          background
          layout="total, sizes, prev, pager, next"
          size="small"
        />
      </div>
    </section>
  </div>
</template>

<style scoped>
.page-heading {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: var(--spacing-section);
}
.permission-description {
  color: var(--color-text-primary);
  line-height: 1.5;
}
.role-reference-count {
  color: var(--color-text-primary);
  font-variant-numeric: tabular-nums;
}
.role-tags {
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
}
</style>
