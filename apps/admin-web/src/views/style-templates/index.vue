<template>
  <section class="ops-page">
    <div class="ops-toolbar">
      <div>
        <h1 class="page-title">风格模板</h1>
        <div class="page-subtitle">管理小程序展示的风格模板、启用状态和 Prompt 配置。</div>
      </div>
      <el-button type="primary" :loading="loading" @click="loadStyles">刷新模板</el-button>
    </div>

    <div class="content-panel filter-panel">
      <div class="filter-row">
        <el-input v-model="search" placeholder="搜索模板名称" clearable style="width: 240px" size="small" />
        <div class="filter-divider"></div>
        <el-select v-model="enabledFilter" clearable placeholder="状态" style="width: 140px" size="small">
          <el-option label="全部" value="" />
          <el-option label="已启用" value="enabled" />
          <el-option label="已禁用" value="disabled" />
        </el-select>
      </div>
    </div>

    <el-alert v-if="errorMessage" :title="errorMessage" type="warning" show-icon :closable="false" />

    <div class="style-grid">
      <div v-for="style in filteredStyles" :key="style.id" class="style-card">
        <div class="style-thumb" :style="{ background: getThumbBg(style.code) }">
          <span class="style-thumb-text">{{ style.name }}</span>
          <span class="style-badge" :class="{ enabled: style.enabled }">
            {{ style.enabled ? "已启用" : "已禁用" }}
          </span>
        </div>
        <div class="style-info">
          <div class="style-name">{{ style.name }}</div>
          <div class="style-meta">{{ getPromptSummary(style.prompt_config) }}</div>
        </div>
        <div class="style-actions">
          <el-button link type="primary" size="small" @click="openEditor(style)">编辑</el-button>
          <el-button v-if="style.enabled" link size="small" @click="openEditor(style)">预览</el-button>
          <el-button v-else link type="success" size="small" @click="toggleEnable(style)">启用</el-button>
        </div>
      </div>
      <div class="style-card style-card-add" @click="openCreate">
        <div class="add-icon">+</div>
        <div class="add-text">新建模板</div>
      </div>
    </div>

    <el-dialog v-model="editorVisible" title="编辑模板配置" width="720px">
      <el-form v-if="editingStyle" label-width="96px">
        <el-form-item label="模板 ID">
          <span class="code-text">{{ editingStyle.id }}</span>
        </el-form-item>
        <el-form-item label="名称">
          <el-input v-model="form.name" />
        </el-form-item>
        <el-form-item label="描述">
          <el-input v-model="form.description" type="textarea" :rows="3" />
        </el-form-item>
        <el-form-item label="启用状态">
          <el-switch v-model="form.enabled" />
        </el-form-item>
        <el-form-item label="Prompt JSON">
          <el-input v-model="form.promptConfigJson" type="textarea" :rows="8" class="json-textarea" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="editorVisible = false">取消</el-button>
        <el-button type="primary" :loading="saving" @click="saveStyle">保存修改</el-button>
      </template>
    </el-dialog>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from "vue";
import { ElMessage } from "element-plus";
import {
  getErrorMessage,
  listStyleTemplates,
  updateStyleTemplate,
  type StyleTemplate,
} from "../../api/client";

const styles = ref<StyleTemplate[]>([]);
const loading = ref(false);
const saving = ref(false);
const errorMessage = ref("");
const search = ref("");
const enabledFilter = ref("");
const editorVisible = ref(false);
const editingStyle = ref<StyleTemplate | null>(null);
const form = reactive({
  description: "", enabled: true, name: "", promptConfigJson: "{}",
});

const thumbColors = [
  "linear-gradient(135deg, #DBEAFE 0%, #BFDBFE 100%)",
  "linear-gradient(135deg, #DCFCE7 0%, #BBF7D0 100%)",
  "linear-gradient(135deg, #EDE9FE 0%, #DDD6FE 100%)",
  "linear-gradient(135deg, #FEF3C7 0%, #FDE68A 100%)",
  "linear-gradient(135deg, #FCE7F3 0%, #FBCFE8 100%)",
];

const filteredStyles = computed(() => {
  return styles.value.filter((s: StyleTemplate) => {
    const matchSearch = !search.value || s.name.toLowerCase().includes(search.value.trim().toLowerCase());
    const matchEnabled = !enabledFilter.value
      || (enabledFilter.value === "enabled" && s.enabled)
      || (enabledFilter.value === "disabled" && !s.enabled);
    return matchSearch && matchEnabled;
  });
});

function getThumbBg(code: string): string {
  let hash = 0;
  for (let i = 0; i < code.length; i++) hash = code.charCodeAt(i) + ((hash << 5) - hash);
  return thumbColors[Math.abs(hash) % thumbColors.length];
}

function getPromptSummary(pc: Record<string, unknown>): string {
  const keys = Object.keys(pc);
  return keys.length > 0 ? keys.slice(0, 3).join(" / ") : "未配置 Prompt";
}

function openEditor(style: StyleTemplate): void {
  editingStyle.value = style;
  form.description = style.description;
  form.enabled = style.enabled;
  form.name = style.name;
  form.promptConfigJson = JSON.stringify(style.prompt_config, null, 2);
  editorVisible.value = true;
}

function openCreate(): void {
  ElMessage.info("新建模板功能即将上线");
}

async function toggleEnable(style: StyleTemplate): Promise<void> {
  try {
    await updateStyleTemplate(style.id, { enabled: !style.enabled });
    ElMessage.success("状态已更新");
    await loadStyles();
  } catch (error) {
    ElMessage.error(getErrorMessage(error, "更新失败"));
  }
}

async function loadStyles(): Promise<void> {
  loading.value = true;
  errorMessage.value = "";
  try { styles.value = await listStyleTemplates(); } catch (error) {
    styles.value = [];
    errorMessage.value = getErrorMessage(error, "风格模板加载失败");
  } finally { loading.value = false; }
}

async function saveStyle(): Promise<void> {
  if (!editingStyle.value) return;
  let promptConfig: Record<string, unknown>;
  try { promptConfig = JSON.parse(form.promptConfigJson) as Record<string, unknown>; } catch {
    ElMessage.error("Prompt JSON 格式不正确"); return;
  }
  saving.value = true;
  try {
    await updateStyleTemplate(editingStyle.value.id, {
      description: form.description, enabled: form.enabled,
      name: form.name, prompt_config: promptConfig,
    });
    ElMessage.success("风格模板已保存");
    editorVisible.value = false;
    await loadStyles();
  } catch (error) {
    ElMessage.error(getErrorMessage(error, "保存失败"));
  } finally { saving.value = false; }
}

onMounted(() => { void loadStyles(); });
</script>

<style scoped>
.filter-panel { margin-bottom: 0; }

.filter-row { display: flex; align-items: center; gap: 12px; }
.filter-divider { width: 1px; height: 20px; background: var(--color-border); }

.style-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 16px;
}

.style-card {
  background: #fff;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-card);
  overflow: hidden;
  transition: box-shadow 0.15s;
}
.style-card:hover { box-shadow: 0 2px 12px rgba(0,0,0,0.06); }

.style-thumb {
  height: 140px;
  position: relative;
  display: flex;
  align-items: center;
  justify-content: center;
}
.style-thumb-text {
  font-size: 16px;
  font-weight: 600;
  color: rgba(0,0,0,0.25);
}
.style-badge {
  position: absolute;
  top: 10px;
  right: 10px;
  padding: 2px 10px;
  border-radius: var(--radius-tag);
  font-size: 11px;
  font-weight: 500;
  background: #F3F4F6;
  color: #6B7280;
}
.style-badge.enabled { background: #DCFCE7; color: #15803D; }

.style-info { padding: 14px 16px 0; }
.style-name { font-size: 14px; font-weight: 600; color: #111827; }
.style-meta {
  font-size: 12px;
  color: #9CA3AF;
  margin-top: 4px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.style-actions {
  padding: 10px 16px 14px;
  display: flex;
  gap: 12px;
}

.style-card-add {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  min-height: 220px;
  border: 2px dashed var(--color-border);
  cursor: pointer;
  background: transparent;
}
.style-card-add:hover { border-color: #2563EB; background: #EFF6FF; }
.add-icon { font-size: 28px; color: #9CA3AF; }
.add-text { font-size: 13px; color: #9CA3AF; margin-top: 8px; }

.json-textarea :deep(textarea) {
  font-family: 'SF Mono', 'Menlo', monospace;
  font-size: 12px;
}
</style>
