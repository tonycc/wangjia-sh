<template>
  <section class="ops-page">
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
          <el-button link type="primary" size="small" @click="openReferenceManager(style)">风格参考图</el-button>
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

    <el-dialog
      v-model="referenceVisible"
      :title="`${referenceStyle?.name ?? ''} · 风格参考图`"
      width="980px"
    >
      <el-alert
        title="风格图只控制材料、色彩、灯光和软装气质，不覆盖门窗、墙体、家具布局与相机。"
        type="info"
        show-icon
        :closable="false"
      />
      <el-form class="reference-upload" label-position="top">
        <div class="reference-form-grid">
          <el-form-item label="适用房间">
            <el-select v-model="referenceForm.roomFamily">
              <el-option
                v-for="option in roomFamilyOptions"
                :key="option.value"
                :label="option.label"
                :value="option.value"
              />
            </el-select>
          </el-form-item>
          <el-form-item label="授权状态">
            <el-select v-model="referenceForm.licenseStatus">
              <el-option label="待审核" value="pending" />
              <el-option label="已批准" value="approved" />
              <el-option label="已拒绝" value="rejected" />
            </el-select>
          </el-form-item>
          <el-form-item label="来源名称">
            <el-input v-model.trim="referenceForm.sourceName" placeholder="例如：品牌官方案例" />
          </el-form-item>
          <el-form-item label="授权名称">
            <el-input v-model.trim="referenceForm.licenseName" placeholder="合同、图库或版权说明" />
          </el-form-item>
        </div>
        <el-form-item label="图片文件">
          <input
            class="file-input"
            type="file"
            accept="image/png,image/jpeg,image/webp"
            @change="handleReferenceFile"
          />
          <span class="field-hint">{{ referenceForm.fileName || "PNG/JPEG/WebP，最大 10 MiB，边长 256–8192 px" }}</span>
        </el-form-item>
        <el-button
          type="primary"
          :loading="referenceUploading"
          :disabled="!referenceForm.imageBase64"
          @click="uploadReference"
        >
          上传为新修订
        </el-button>
      </el-form>

      <el-table v-loading="referenceLoading" :data="referenceAssets" empty-text="暂无风格参考图">
        <el-table-column label="预览" width="104">
          <template #default="{ row }">
            <el-image
              v-if="row.preview_url"
              class="reference-preview"
              :src="row.preview_url"
              :preview-src-list="[row.preview_url]"
              fit="cover"
              preview-teleported
            />
            <span v-else>不可预览</span>
          </template>
        </el-table-column>
        <el-table-column label="房间 / 修订" width="130">
          <template #default="{ row }">
            <div>{{ roomFamilyLabel(row.room_family) }}</div>
            <span class="field-hint">R{{ row.revision }} · {{ row.width }}×{{ row.height }}</span>
          </template>
        </el-table-column>
        <el-table-column label="启用状态" width="130">
          <template #default="{ row }">
            <el-select v-model="row.status" size="small">
              <el-option label="草稿" value="draft" />
              <el-option label="启用" value="active" />
              <el-option label="停用" value="inactive" />
            </el-select>
          </template>
        </el-table-column>
        <el-table-column label="质量审核" width="130">
          <template #default="{ row }">
            <el-select v-model="row.quality_status" size="small">
              <el-option label="待审核" value="pending" />
              <el-option label="已批准" value="approved" />
              <el-option label="已拒绝" value="rejected" />
            </el-select>
          </template>
        </el-table-column>
        <el-table-column label="授权审核" width="130">
          <template #default="{ row }">
            <el-select v-model="row.license_status" size="small">
              <el-option label="待审核" value="pending" />
              <el-option label="已批准" value="approved" />
              <el-option label="已拒绝" value="rejected" />
            </el-select>
          </template>
        </el-table-column>
        <el-table-column label="来源" min-width="130">
          <template #default="{ row }">
            <div>{{ row.source_name || "—" }}</div>
            <span class="field-hint">{{ row.license_name || "无授权说明" }}</span>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="82" fixed="right">
          <template #default="{ row }">
            <el-button link type="primary" :loading="referenceSavingId === row.id" @click="saveReference(row)">
              保存
            </el-button>
          </template>
        </el-table-column>
      </el-table>
      <template #footer>
        <el-button @click="referenceVisible = false">关闭</el-button>
      </template>
    </el-dialog>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from "vue";
import { ElMessage } from "element-plus";
import {
  createStyleReferenceAsset,
  getErrorMessage,
  listStyleReferenceAssets,
  listStyleTemplates,
  updateStyleReferenceAsset,
  updateStyleTemplate,
  type StyleReferenceAsset,
  type StyleReferenceReviewStatus,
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
const referenceVisible = ref(false);
const referenceStyle = ref<StyleTemplate | null>(null);
const referenceAssets = ref<StyleReferenceAsset[]>([]);
const referenceLoading = ref(false);
const referenceUploading = ref(false);
const referenceSavingId = ref("");
const form = reactive({
  description: "", enabled: true, name: "", promptConfigJson: "{}",
});
const referenceForm = reactive({
  roomFamily: "all",
  imageBase64: "",
  mimeType: "" as "" | "image/png" | "image/jpeg" | "image/webp",
  fileName: "",
  sourceName: "",
  licenseStatus: "pending" as StyleReferenceReviewStatus,
  licenseName: "",
});
const roomFamilyOptions = [
  { label: "全部空间", value: "all" },
  { label: "卧室", value: "bedroom" },
  { label: "客厅 / 客餐厅", value: "living_room" },
  { label: "餐厅", value: "dining_room" },
  { label: "卫生间", value: "bathroom" },
  { label: "厨房", value: "kitchen" },
  { label: "阳台", value: "balcony" },
  { label: "衣帽间", value: "wardrobe" },
  { label: "其他", value: "other" },
];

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

async function openReferenceManager(style: StyleTemplate): Promise<void> {
  referenceStyle.value = style;
  referenceVisible.value = true;
  await loadReferenceAssets();
}

async function loadReferenceAssets(): Promise<void> {
  if (!referenceStyle.value) return;
  referenceLoading.value = true;
  try {
    referenceAssets.value = await listStyleReferenceAssets(referenceStyle.value.id);
  } catch (error) {
    referenceAssets.value = [];
    ElMessage.error(getErrorMessage(error, "风格参考图加载失败"));
  } finally {
    referenceLoading.value = false;
  }
}

function handleReferenceFile(event: Event): void {
  const input = event.target as HTMLInputElement;
  const file = input.files?.[0];
  referenceForm.imageBase64 = "";
  referenceForm.mimeType = "";
  referenceForm.fileName = "";
  if (!file) return;
  if (!["image/png", "image/jpeg", "image/webp"].includes(file.type)) {
    ElMessage.error("仅支持 PNG、JPEG 或 WebP");
    input.value = "";
    return;
  }
  if (file.size > 10 * 1024 * 1024) {
    ElMessage.error("图片不能超过 10 MiB");
    input.value = "";
    return;
  }
  const reader = new FileReader();
  reader.onload = () => {
    const result = String(reader.result ?? "");
    referenceForm.imageBase64 = result.split(",", 2)[1] ?? "";
    referenceForm.mimeType = file.type as "image/png" | "image/jpeg" | "image/webp";
    referenceForm.fileName = file.name;
  };
  reader.onerror = () => ElMessage.error("图片读取失败");
  reader.readAsDataURL(file);
}

async function uploadReference(): Promise<void> {
  if (!referenceStyle.value || !referenceForm.imageBase64 || !referenceForm.mimeType) return;
  referenceUploading.value = true;
  try {
    await createStyleReferenceAsset(referenceStyle.value.id, {
      room_family: referenceForm.roomFamily,
      image_base64: referenceForm.imageBase64,
      mime_type: referenceForm.mimeType,
      source_name: referenceForm.sourceName || null,
      license_status: referenceForm.licenseStatus,
      license_name: referenceForm.licenseName || null,
    });
    referenceForm.imageBase64 = "";
    referenceForm.mimeType = "";
    referenceForm.fileName = "";
    ElMessage.success("已上传为草稿，请完成质量与授权审核后启用");
    await loadReferenceAssets();
  } catch (error) {
    ElMessage.error(getErrorMessage(error, "风格参考图上传失败"));
  } finally {
    referenceUploading.value = false;
  }
}

async function saveReference(asset: StyleReferenceAsset): Promise<void> {
  referenceSavingId.value = asset.id;
  try {
    await updateStyleReferenceAsset(asset.id, {
      status: asset.status,
      quality_status: asset.quality_status,
      license_status: asset.license_status,
      license_name: asset.license_name,
    });
    ElMessage.success("风格参考图状态已保存");
    await loadReferenceAssets();
  } catch (error) {
    ElMessage.error(getErrorMessage(error, "状态保存失败"));
    await loadReferenceAssets();
  } finally {
    referenceSavingId.value = "";
  }
}

function roomFamilyLabel(value: string): string {
  return roomFamilyOptions.find((option) => option.value === value)?.label ?? value;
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

.reference-upload {
  padding: 16px 0 20px;
}
.reference-form-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 0 12px;
}
.file-input {
  max-width: 320px;
}
.field-hint {
  margin-left: 8px;
  color: #9CA3AF;
  font-size: 11px;
}
.reference-preview {
  width: 72px;
  height: 56px;
  border-radius: 4px;
}
</style>
