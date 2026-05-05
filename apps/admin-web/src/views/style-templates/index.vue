<template>
  <section>
    <h1 class="page-title">风格模板</h1>
    <div class="page-subtitle">管理小程序展示的风格名称、描述、启用状态和 prompt/config。</div>

    <div class="toolbar">
      <div class="muted">当前列表来自公开风格模板接口，仅包含已启用模板。</div>
      <el-button type="primary" :loading="loading" @click="loadStyles">刷新</el-button>
    </div>

    <el-alert v-if="errorMessage" :title="errorMessage" type="warning" show-icon :closable="false" class="styles-alert" />

    <div class="content-panel">
      <el-table :data="styles" empty-text="暂无风格模板" stripe>
        <el-table-column prop="code" label="Code" width="160" />
        <el-table-column prop="name" label="名称" width="160" />
        <el-table-column prop="description" label="描述" min-width="260" />
        <el-table-column label="启用" width="100">
          <template #default="{ row }">
            <el-tag :type="row.enabled ? 'success' : 'info'" effect="plain">{{ row.enabled ? "启用" : "停用" }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="120" fixed="right">
          <template #default="{ row }">
            <el-button link type="primary" @click="openEditor(row)">编辑</el-button>
          </template>
        </el-table-column>
      </el-table>
    </div>

    <el-dialog v-model="editorVisible" title="编辑风格模板" width="720px">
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
        <el-button type="primary" :loading="saving" @click="saveStyle">保存</el-button>
      </template>
    </el-dialog>
  </section>
</template>

<script setup lang="ts">
import { ElMessage } from "element-plus";
import { onMounted, reactive, ref } from "vue";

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
const editorVisible = ref(false);
const editingStyle = ref<StyleTemplate | null>(null);
const form = reactive({
  description: "",
  enabled: true,
  name: "",
  promptConfigJson: "{}",
});

function openEditor(style: StyleTemplate): void {
  editingStyle.value = style;
  form.description = style.description;
  form.enabled = style.enabled;
  form.name = style.name;
  form.promptConfigJson = JSON.stringify(style.prompt_config, null, 2);
  editorVisible.value = true;
}

async function loadStyles(): Promise<void> {
  loading.value = true;
  errorMessage.value = "";

  try {
    styles.value = await listStyleTemplates();
  } catch (error) {
    styles.value = [];
    errorMessage.value = getErrorMessage(error, "风格模板加载失败");
  } finally {
    loading.value = false;
  }
}

async function saveStyle(): Promise<void> {
  if (!editingStyle.value) {
    return;
  }

  let promptConfig: Record<string, unknown>;

  try {
    promptConfig = JSON.parse(form.promptConfigJson) as Record<string, unknown>;
  } catch {
    ElMessage.error("Prompt JSON 格式不正确");
    return;
  }

  saving.value = true;

  try {
    await updateStyleTemplate(editingStyle.value.id, {
      description: form.description,
      enabled: form.enabled,
      name: form.name,
      prompt_config: promptConfig,
    });
    ElMessage.success("风格模板已保存");
    editorVisible.value = false;
    await loadStyles();
  } catch (error) {
    ElMessage.error(getErrorMessage(error, "风格模板保存失败"));
  } finally {
    saving.value = false;
  }
}

onMounted(() => {
  void loadStyles();
});
</script>

<style scoped>
.styles-alert {
  margin-bottom: 14px;
}

.json-textarea :deep(textarea) {
  font-family: "SFMono-Regular", Consolas, "Liberation Mono", monospace;
  font-size: 12px;
}
</style>
