<script setup lang="ts">
import { computed, ref, watch } from "vue";
import type { PermissionInfo } from "../../api/client";

interface PermissionGroup {
  key: string;
  label: string;
  order: number;
  permissions: PermissionInfo[];
}

const props = defineProps<{
  modelValue: string[];
  permissions: PermissionInfo[];
  lockedCodes?: string[];
}>();

const emit = defineEmits<{
  (e: "update:modelValue", value: string[]): void;
}>();

const searchQuery = ref("");
const activeGroupKey = ref("");
const selectedSet = computed(() => new Set(props.modelValue));
const lockedSet = computed(() => new Set(props.lockedCodes ?? []));
const allLocked = computed(() =>
  props.permissions.length > 0
  && props.permissions.every((permission) => lockedSet.value.has(permission.code)),
);

function isLocked(code: string) {
  return lockedSet.value.has(code);
}

function groupFullyLocked(group: PermissionGroup) {
  return group.permissions.every((permission) => isLocked(permission.code));
}

const permissionGroups = computed<PermissionGroup[]>(() => {
  const groups = new Map<string, PermissionGroup>();
  for (const permission of props.permissions) {
    const existing = groups.get(permission.category);
    if (existing) {
      existing.permissions.push(permission);
      continue;
    }
    groups.set(permission.category, {
      key: permission.category,
      label: permission.category_name,
      order: permission.category_order,
      permissions: [permission],
    });
  }
  return [...groups.values()]
    .sort((left, right) => left.order - right.order || left.label.localeCompare(right.label))
    .map((group) => ({
      ...group,
      permissions: [...group.permissions].sort((left, right) =>
        left.code.localeCompare(right.code)),
    }));
});

watch(
  permissionGroups,
  (groups) => {
    if (!groups.some((group) => group.key === activeGroupKey.value)) {
      activeGroupKey.value = groups[0]?.key ?? "";
    }
  },
  { immediate: true },
);

const activeGroup = computed(() =>
  permissionGroups.value.find((group) => group.key === activeGroupKey.value)
);

const normalizedSearch = computed(() => searchQuery.value.trim().toLowerCase());

const filteredGroups = computed<PermissionGroup[]>(() => {
  if (!normalizedSearch.value) {
    return activeGroup.value ? [activeGroup.value] : [];
  }
  return permissionGroups.value.flatMap((group) => {
    const permissions = group.permissions.filter((permission) =>
      [permission.code, permission.description ?? "", group.label]
        .some((value) => value.toLowerCase().includes(normalizedSearch.value))
    );
    return permissions.length ? [{ ...group, permissions }] : [];
  });
});

const searchResultCount = computed(() =>
  filteredGroups.value.reduce((total, group) => total + group.permissions.length, 0)
);

function toggle(code: string) {
  if (isLocked(code)) return;
  const next = new Set(selectedSet.value);
  if (next.has(code)) {
    next.delete(code);
  } else {
    next.add(code);
  }
  emit("update:modelValue", [...next]);
}

const allCodes = computed(() =>
  props.permissions.map((permission) => permission.code)
);

function selectAll() {
  const hiddenLocked = props.modelValue.filter(
    (code) => isLocked(code) && !allCodes.value.includes(code),
  );
  emit("update:modelValue", [...new Set([...allCodes.value, ...hiddenLocked])]);
}

function clearAll() {
  const visibleLocked = allCodes.value.filter((code) => isLocked(code));
  const hiddenLocked = props.modelValue.filter(
    (code) => isLocked(code) && !visibleLocked.includes(code),
  );
  emit("update:modelValue", [...visibleLocked, ...hiddenLocked]);
}

function selectGroup(group: PermissionGroup) {
  const next = new Set(props.modelValue);
  group.permissions.forEach((permission) => next.add(permission.code));
  emit("update:modelValue", [...next]);
}

function clearGroup(group: PermissionGroup) {
  const groupCodes = new Set(group.permissions.map((permission) => permission.code));
  emit(
    "update:modelValue",
    props.modelValue.filter((code) => !groupCodes.has(code) || isLocked(code)),
  );
}

function selectedGroupCount(group: PermissionGroup) {
  return group.permissions.filter((permission) => selectedSet.value.has(permission.code)).length;
}

const selectedCount = computed(() => props.modelValue.length);
</script>

<template>
  <div class="perm-picker">
    <div class="perm-toolbar">
      <el-input
        v-model="searchQuery"
        clearable
        placeholder="搜索权限名称或 Code"
        class="perm-search"
      />
      <div class="perm-summary">
        <span class="perm-count">已选 {{ selectedCount }} 项</span>
        <template v-if="!allLocked">
          <el-button size="small" text @click="selectAll">全部选择</el-button>
          <el-button size="small" text @click="clearAll">全部清空</el-button>
        </template>
      </div>
    </div>

    <div v-if="permissionGroups.length" class="perm-tabs" role="tablist">
      <button
        v-for="group in permissionGroups"
        :key="group.key"
        type="button"
        class="perm-tab"
        :class="{ active: group.key === activeGroupKey && !normalizedSearch }"
        :aria-selected="group.key === activeGroupKey && !normalizedSearch"
        @click="activeGroupKey = group.key; searchQuery = ''"
      >
        <span>{{ group.label }}</span>
        <span class="perm-tab-count">
          {{ selectedGroupCount(group) }}/{{ group.permissions.length }}
        </span>
      </button>
    </div>

    <div class="perm-content">
      <div v-if="normalizedSearch" class="search-result-count">
        找到 {{ searchResultCount }} 项权限
      </div>
      <section v-for="group in filteredGroups" :key="group.key" class="perm-group">
        <div class="perm-group-header">
          <div>
            <span class="perm-group-label">{{ group.label }}</span>
            <span class="perm-group-count">
              已选 {{ selectedGroupCount(group) }} / {{ group.permissions.length }}
            </span>
          </div>
          <div v-if="!groupFullyLocked(group)" class="perm-group-actions">
            <el-button size="small" text @click="selectGroup(group)">本组全选</el-button>
            <el-button size="small" text @click="clearGroup(group)">清空本组</el-button>
          </div>
        </div>
        <el-checkbox-group :model-value="props.modelValue" class="perm-checks">
          <div
            v-for="permission in group.permissions"
            :key="permission.code"
            class="perm-item"
            :class="{ selected: selectedSet.has(permission.code) }"
          >
            <el-checkbox
              :label="permission.code"
              :value="permission.code"
              :disabled="isLocked(permission.code)"
              @change="toggle(permission.code)"
            >
              <span class="perm-item-content">
                <span class="perm-name">{{ permission.description || "暂无权限说明" }}</span>
                <code class="perm-code">{{ permission.code }}</code>
              </span>
            </el-checkbox>
          </div>
        </el-checkbox-group>
      </section>
      <el-empty
        v-if="!filteredGroups.length"
        :description="permissionGroups.length ? '没有匹配的权限' : '暂无可分配权限'"
        :image-size="64"
      />
    </div>
  </div>
</template>

<style scoped>
.perm-picker {
  border: 1px solid #dde5d9;
  border-radius: 6px;
  overflow: hidden;
  width: 100%;
}
.perm-toolbar {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 12px;
  padding: 12px 16px;
  border-bottom: 1px solid #e7ece4;
  background: #fafcf9;
}
.perm-search {
  width: min(280px, 48%);
}
.perm-summary {
  display: flex;
  align-items: center;
  white-space: nowrap;
}
.perm-count {
  font-size: 13px;
  color: #667166;
  margin-right: 4px;
}
.perm-tabs {
  display: flex;
  gap: 4px;
  overflow-x: auto;
  padding: 8px 12px 0;
  border-bottom: 1px solid #e7ece4;
  background: #fff;
}
.perm-tab {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  flex: 0 0 auto;
  padding: 8px 10px;
  border: 0;
  border-bottom: 2px solid transparent;
  background: transparent;
  color: #667166;
  font: inherit;
  font-size: 13px;
  cursor: pointer;
}
.perm-tab:hover,
.perm-tab.active {
  color: var(--color-primary);
}
.perm-tab.active {
  border-bottom-color: var(--color-primary);
  font-weight: 600;
}
.perm-tab-count {
  padding: 1px 6px;
  border-radius: 10px;
  background: #eef3eb;
  color: #667166;
  font-size: 11px;
}
.perm-content {
  min-height: 220px;
  max-height: clamp(260px, 38vh, 360px);
  overflow-y: auto;
  padding: 14px 16px 16px;
}
.search-result-count {
  margin-bottom: 10px;
  color: #667166;
  font-size: 12px;
}
.perm-group {
  margin-bottom: 16px;
}
.perm-group:last-child {
  margin-bottom: 0;
}
.perm-group-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  min-height: 28px;
  margin-bottom: 8px;
}
.perm-group-label {
  font-size: 13px;
  font-weight: 600;
  color: var(--color-text-primary);
}
.perm-group-count {
  margin-left: 8px;
  color: #879087;
  font-size: 12px;
}
.perm-group-actions {
  display: flex;
  flex: 0 0 auto;
}
.perm-checks {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 8px;
}
.perm-item {
  min-width: 0;
  min-height: 62px;
  padding: 8px 10px;
  border: 1px solid #e2e8df;
  border-radius: 6px;
  background: #fff;
  transition: border-color 0.15s ease, background-color 0.15s ease;
}
.perm-item:hover {
  border-color: #aebca7;
}
.perm-item.selected {
  border-color: #87a77e;
  background: #f4f8f2;
}
.perm-item-content {
  display: grid;
  gap: 3px;
  min-width: 0;
}
.perm-name,
.perm-code {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.perm-name {
  color: var(--color-text-primary);
  font-size: 13px;
  line-height: 20px;
}
.perm-code {
  color: #7b857b;
  font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
  font-size: 11px;
  line-height: 18px;
}
:deep(.perm-item .el-checkbox) {
  width: 100%;
  height: auto;
  margin-right: 0;
  align-items: flex-start;
}
:deep(.perm-item .el-checkbox__input) {
  margin-top: 3px;
}
:deep(.perm-item .el-checkbox__label) {
  min-width: 0;
  flex: 1;
  padding-left: 8px;
  line-height: normal;
}

@media (max-width: 640px) {
  .perm-toolbar {
    align-items: stretch;
    flex-direction: column;
  }
  .perm-search {
    width: 100%;
  }
  .perm-summary {
    justify-content: space-between;
  }
  .perm-checks {
    grid-template-columns: 1fr;
  }
}
</style>
