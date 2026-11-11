<script setup lang="ts">
import { computed, onMounted, reactive, ref } from "vue";
import { ElMessageBox } from "element-plus";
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
const draft = reactive<Record<string, string>>({});

const groups = computed(() => {
  const items = new Map<string, NavigationEntry[]>();
  for (const entry of entries.value) {
    if (entry.kind !== "item" || !entry.parent_key) continue;
    const list = items.get(entry.parent_key) ?? [];
    list.push(entry);
    items.set(entry.parent_key, list);
  }
  return entries.value
    .filter((entry) => entry.kind === "group")
    .map((entry) => ({ entry, items: items.get(entry.key) ?? [] }));
});

function fillDraft(next: NavigationEntry[]) {
  entries.value = next;
  for (const entry of next) draft[entry.key] = entry.label;
}

async function load() {
  const tenantId = identity.tenantId;
  if (!tenantId) return;
  loading.value = true;
  errorMsg.value = "";
  try {
    const response = await getNavigation(tenantId);
    fillDraft(response.entries);
    navigation.apply(response.entries);
  } catch (error) {
    errorMsg.value = getErrorMessage(error, "菜单名称加载失败");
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
  if (!tenantId || saving.value) return;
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
    const response = await updateNavigation(tenantId, labels);
    fillDraft(response.entries);
    navigation.apply(response.entries);
    successMsg.value = "已保存。左侧导航和对应页面标题会使用新名称。";
  } catch (error) {
    errorMsg.value = getErrorMessage(error, "保存失败");
  } finally {
    saving.value = false;
  }
}

async function restoreDefaults() {
  const tenantId = identity.tenantId;
  if (!tenantId || saving.value) return;
  try {
    await ElMessageBox.confirm(
      "恢复后，左侧导航会回到系统默认名称。",
      "恢复默认名称",
      { confirmButtonText: "恢复", cancelButtonText: "取消", type: "warning" },
    );
  } catch {
    return;
  }
  saving.value = true;
  errorMsg.value = "";
  successMsg.value = "";
  try {
    const response = await updateNavigation(tenantId, {});
    fillDraft(response.entries);
    navigation.apply(response.entries);
    successMsg.value = "已恢复默认名称。";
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
        <div>
          <div class="panel-title">菜单名称</div>
          <div class="status-note">只影响本企业的左侧导航和对应页面标题。留空或改回默认名称都会恢复系统原名，权限目录中的名称不变。</div>
        </div>
      </div>
      <div class="name-table">
        <div class="name-row name-head">
          <span>默认名称</span>
          <span>显示名称</span>
        </div>
        <template v-for="group in groups" :key="group.entry.key">
          <div class="name-row group-row">
            <span>{{ group.entry.default_label }}</span>
            <el-input
              v-model="draft[group.entry.key]"
              :maxlength="LABEL_MAX"
              :placeholder="group.entry.default_label"
              :aria-label="`${group.entry.default_label}的显示名称`"
            />
          </div>
          <div v-for="item in group.items" :key="item.key" class="name-row item-row">
            <span>{{ item.default_label }}</span>
            <el-input
              v-model="draft[item.key]"
              :maxlength="LABEL_MAX"
              :placeholder="item.default_label"
              :aria-label="`${item.default_label}的显示名称`"
            />
          </div>
        </template>
      </div>
      <div class="form-actions">
        <el-button :disabled="saving" @click="restoreDefaults">恢复默认</el-button>
        <el-button type="primary" :loading="saving" @click="save">保存</el-button>
      </div>
    </section>
  </div>
</template>

<style scoped>
.name-table { max-width: 640px; }
.name-row {
  display: grid;
  grid-template-columns: 160px minmax(0, 1fr);
  gap: 16px;
  align-items: center;
  padding: 8px 0;
}
.name-head {
  color: var(--color-text-muted);
  font-size: var(--font-size-badge);
  font-weight: 600;
}
.group-row { font-weight: 600; }
.item-row span { padding-left: 16px; }
.form-actions {
  display: flex;
  justify-content: flex-end;
  gap: 8px;
  margin-top: 16px;
}
</style>
