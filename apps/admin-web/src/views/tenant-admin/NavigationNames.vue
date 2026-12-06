<script setup lang="ts">
import { computed, onMounted, reactive, ref } from "vue";
import { ElMessageBox } from "element-plus";
import { ArrowDown, ArrowUp, Rank } from "@element-plus/icons-vue";
import { getErrorMessage } from "../../api/client";
import {
  getNavigation,
  updateNavigation,
  type NavigationEntry,
} from "../../api/navigation";
import { useIdentityStore } from "../../stores/identity";
import { useNavigationStore } from "../../stores/navigation";

const LABEL_MAX = 16;
const identity = useIdentityStore();
const navigation = useNavigationStore();
const loading = ref(false);
const saving = ref(false);
const errorMsg = ref("");
const successMsg = ref("");
const entries = ref<NavigationEntry[]>([]);
const groupOrder = ref<string[]>([]);
const draft = reactive<Record<string, string>>({});
const draggingKey = ref("");
const dragOverKey = ref("");

const canManage = computed(
  () =>
    identity.hasPermission("tenant:navigation:manage") ||
    identity.hasPermission("tenant:profile:manage"),
);

const groups = computed(() => {
  const groupMap = new Map<string, NavigationEntry>();
  const items = new Map<string, NavigationEntry[]>();
  for (const entry of entries.value) {
    if (entry.kind === "group") {
      groupMap.set(entry.key, entry);
    } else if (entry.kind === "item" && entry.parent_key) {
      const list = items.get(entry.parent_key) ?? [];
      list.push(entry);
      items.set(entry.parent_key, list);
    }
  }
  return groupOrder.value
    .map((key) => groupMap.get(key))
    .filter((entry): entry is NavigationEntry => Boolean(entry))
    .map((entry) => ({ entry, items: items.get(entry.key) ?? [] }));
});

function fillDraft(nextEntries: NavigationEntry[], nextGroupOrder?: string[]) {
  entries.value = nextEntries;
  const defaultKeys = nextEntries
    .filter((entry) => entry.kind === "group")
    .map((entry) => entry.key);
  const valid = new Set(defaultKeys);
  const ordered: string[] = [];
  for (const key of nextGroupOrder ?? []) {
    if (valid.has(key) && !ordered.includes(key)) ordered.push(key);
  }
  for (const key of defaultKeys) {
    if (!ordered.includes(key)) ordered.push(key);
  }
  groupOrder.value = ordered;
  for (const entry of nextEntries) draft[entry.key] = entry.label;
}

function moveGroup(index: number, delta: -1 | 1) {
  const nextIndex = index + delta;
  if (nextIndex < 0 || nextIndex >= groupOrder.value.length) return;
  const next = [...groupOrder.value];
  [next[index], next[nextIndex]] = [next[nextIndex], next[index]];
  groupOrder.value = next;
}

function moveGroupTo(sourceKey: string, targetKey: string) {
  const fromIndex = groupOrder.value.indexOf(sourceKey);
  const toIndex = groupOrder.value.indexOf(targetKey);
  if (fromIndex === -1 || toIndex === -1 || fromIndex === toIndex) return;
  const next = [...groupOrder.value];
  const [moved] = next.splice(fromIndex, 1);
  next.splice(toIndex, 0, moved);
  groupOrder.value = next;
}

function onDragStart(event: DragEvent, key: string) {
  if (!canManage.value || saving.value) {
    event.preventDefault();
    return;
  }
  const target = event.target as HTMLElement | null;
  if (target?.closest("input, textarea, button")) {
    event.preventDefault();
    return;
  }
  draggingKey.value = key;
  if (event.dataTransfer) {
    event.dataTransfer.effectAllowed = "move";
    event.dataTransfer.setData("text/plain", key);
  }
}

function onDragOver(key: string) {
  if (!draggingKey.value || draggingKey.value === key) {
    dragOverKey.value = "";
    return;
  }
  dragOverKey.value = key;
}

function onDrop(event: DragEvent, targetKey: string) {
  const sourceKey = draggingKey.value || event.dataTransfer?.getData("text/plain") || "";
  if (sourceKey && sourceKey !== targetKey) {
    moveGroupTo(sourceKey, targetKey);
  }
  onDragEnd();
}

function onDragEnd() {
  draggingKey.value = "";
  dragOverKey.value = "";
}

async function load() {
  const tenantId = identity.tenantId;
  if (!tenantId) return;
  loading.value = true;
  errorMsg.value = "";
  try {
    const response = await getNavigation(tenantId);
    fillDraft(response.entries, response.group_order);
    navigation.apply(response.entries, response.group_order);
  } catch (error) {
    errorMsg.value = getErrorMessage(error, "菜单配置加载失败");
  } finally {
    loading.value = false;
  }
}

function labelsToSave() {
  const labels: Record<string, string> = {};
  for (const entry of entries.value) {
    const label = (draft[entry.key] ?? "").trim();
    if (!label || label === entry.default_label) continue;
    if (label.length > LABEL_MAX) {
      throw new Error(`「${entry.default_label}」最多 ${LABEL_MAX} 个字`);
    }
    labels[entry.key] = label;
  }
  return labels;
}

async function save() {
  const tenantId = identity.tenantId;
  if (!tenantId || saving.value || !canManage.value) return;
  errorMsg.value = "";
  successMsg.value = "";
  let labels: Record<string, string>;
  try {
    labels = labelsToSave();
  } catch (error) {
    errorMsg.value = error instanceof Error ? error.message : "菜单名称不正确";
    return;
  }
  saving.value = true;
  try {
    const response = await updateNavigation(tenantId, {
      labels,
      group_order: [...groupOrder.value],
    });
    fillDraft(response.entries, response.group_order);
    navigation.apply(response.entries, response.group_order);
    successMsg.value = "已保存。左侧导航和对应页面标题已更新。";
  } catch (error) {
    errorMsg.value = getErrorMessage(error, "保存失败");
  } finally {
    saving.value = false;
  }
}

async function restoreDefaults() {
  const tenantId = identity.tenantId;
  if (!tenantId || saving.value || !canManage.value) return;
  try {
    await ElMessageBox.confirm(
      "恢复后，左侧导航的名称和一级菜单顺序将回到系统默认。",
      "恢复默认设置",
      { confirmButtonText: "恢复", cancelButtonText: "取消", type: "warning" },
    );
  } catch {
    return;
  }
  saving.value = true;
  errorMsg.value = "";
  successMsg.value = "";
  try {
    const response = await updateNavigation(tenantId, {
      labels: {},
      group_order: [],
    });
    fillDraft(response.entries, response.group_order);
    navigation.apply(response.entries, response.group_order);
    successMsg.value = "已恢复默认设置。";
  } catch (error) {
    errorMsg.value = getErrorMessage(error, "恢复失败");
  } finally {
    saving.value = false;
  }
}

onMounted(load);
</script>

<template>
  <div class="ops-page" v-loading="loading">
    <el-alert v-if="errorMsg" :title="errorMsg" type="error" show-icon @close="errorMsg = ''" />
    <el-alert v-if="successMsg" :title="successMsg" type="success" show-icon @close="successMsg = ''" />
    <section class="content-panel">
      <div class="panel-heading">
        <div class="panel-title heading-title">菜单管理</div>
        <div v-if="canManage" class="heading-actions">
          <el-button :disabled="saving" data-action="restore-defaults" @click="restoreDefaults">
            恢复默认
          </el-button>
          <el-button type="primary" :loading="saving" data-action="save-navigation" @click="save">
            保存
          </el-button>
        </div>
      </div>

      <div class="menu-manager">
        <div class="menu-row menu-head">
          <span aria-hidden="true"></span>
          <span>默认名称</span>
          <span>显示名称</span>
          <span v-if="canManage" class="order-col">位置</span>
        </div>

        <div class="menu-group-list">
          <div
            v-for="(group, index) in groups"
            :key="group.entry.key"
            class="menu-group-card"
            :class="{
              'is-dragging': draggingKey === group.entry.key,
              'is-drag-over': dragOverKey === group.entry.key,
            }"
            :data-group-key="group.entry.key"
            :draggable="canManage && !saving"
            @dragstart="onDragStart($event, group.entry.key)"
            @dragover.prevent="onDragOver(group.entry.key)"
            @drop.prevent="onDrop($event, group.entry.key)"
            @dragend="onDragEnd"
          >
            <div class="menu-row group-row">
              <div class="drag-cell">
                <el-icon v-if="canManage" class="drag-handle" aria-hidden="true">
                  <Rank />
                </el-icon>
                <span class="group-index">{{ index + 1 }}</span>
              </div>
              <span class="group-default-label">{{ group.entry.default_label }}</span>
              <el-input
                v-model="draft[group.entry.key]"
                :disabled="!canManage || saving"
                :maxlength="LABEL_MAX"
                :placeholder="group.entry.default_label"
                :aria-label="`${group.entry.default_label}的显示名称`"
              />
              <div v-if="canManage" class="order-actions">
                <el-button
                  text
                  size="small"
                  :disabled="saving || index === 0"
                  data-action="move-group-up"
                  :aria-label="`上移${group.entry.default_label}`"
                  @click="moveGroup(index, -1)"
                >
                  <el-icon><ArrowUp /></el-icon>
                </el-button>
                <el-button
                  text
                  size="small"
                  :disabled="saving || index === groups.length - 1"
                  data-action="move-group-down"
                  :aria-label="`下移${group.entry.default_label}`"
                  @click="moveGroup(index, 1)"
                >
                  <el-icon><ArrowDown /></el-icon>
                </el-button>
              </div>
            </div>

            <div v-if="group.items.length > 0" class="group-items">
              <div v-for="item in group.items" :key="item.key" class="menu-row item-row">
                <span aria-hidden="true"></span>
                <span class="item-default-label">{{ item.default_label }}</span>
                <el-input
                  v-model="draft[item.key]"
                  :disabled="!canManage || saving"
                  :maxlength="LABEL_MAX"
                  :placeholder="item.default_label"
                  :aria-label="`${item.default_label}的显示名称`"
                />
                <span v-if="canManage" aria-hidden="true"></span>
              </div>
            </div>
          </div>
        </div>
      </div>
    </section>
  </div>
</template>

<style scoped>
.heading-title {
  margin-bottom: 0;
}
.heading-actions {
  display: flex;
  align-items: center;
  gap: 8px;
}
.menu-manager {
  max-width: 760px;
}
.menu-row {
  display: grid;
  grid-template-columns: 44px 160px minmax(0, 1fr) 76px;
  gap: 12px;
  align-items: center;
}
.menu-head {
  padding: 0 12px 8px;
  color: var(--color-text-muted);
  font-size: var(--font-size-badge);
  font-weight: var(--font-weight-title);
}
.order-col {
  text-align: center;
}
.menu-group-list {
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.menu-group-card {
  border: 1px solid var(--color-border);
  border-radius: var(--radius-button);
  background: var(--color-bg-base);
  overflow: hidden;
  transition: border-color 0.15s, opacity 0.15s;
}
.menu-group-card.is-dragging {
  opacity: 0.5;
}
.menu-group-card.is-drag-over {
  border-color: var(--color-primary);
  box-shadow: 0 0 0 1px var(--color-primary);
}
.group-row {
  padding: 8px 12px;
  background: var(--color-bg-page);
  font-weight: var(--font-weight-title);
  color: var(--color-text-heading);
}
.drag-cell {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  color: var(--color-text-muted);
}
.drag-handle {
  cursor: grab;
  font-size: 14px;
}
.drag-handle:active {
  cursor: grabbing;
}
.group-index {
  font-size: var(--font-size-caption);
  font-variant-numeric: tabular-nums;
}
.group-default-label {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.order-actions {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 2px;
}
.order-actions :deep(.el-button) {
  padding: 4px 6px;
  margin-left: 0;
}
.group-items {
  border-top: 1px solid var(--color-border);
}
.item-row {
  padding: 6px 12px;
}
.item-row + .item-row {
  border-top: 1px solid var(--color-bg-subtle);
}
.item-default-label {
  padding-left: 12px;
  color: var(--color-text-primary);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
</style>
