<template>
  <section class="ops-page">
    <div class="content-panel filter-panel">
      <div class="filter-row">
        <el-input v-model="search" placeholder="搜索设计风格名称" clearable style="width: 240px" size="small" />
        <div class="filter-divider"></div>
        <el-select v-model="enabledFilter" clearable placeholder="状态" style="width: 140px" size="small">
          <el-option label="全部" value="" />
          <el-option label="已启用" value="enabled" />
          <el-option label="已禁用" value="disabled" />
        </el-select>
        <div class="filter-spacer"></div>
      </div>
    </div>

    <el-alert
      title="设计风格与封面图由平台统一管理，当前为只读视图；可管理本租户的风格参考图。平台管理入口将在后续版本提供。"
      type="info"
      show-icon
      :closable="false"
    />

    <el-alert v-if="errorMessage" :title="errorMessage" type="warning" show-icon :closable="false" />

    <div class="content-panel">
      <el-table v-loading="loading" :data="pagedStyles" empty-text="暂无设计风格">
        <el-table-column label="设计风格" min-width="200">
          <template #default="{ row }">
            <div class="style-cell">
              <span class="style-swatch" :style="{ background: getThumbBg(row.code) }"></span>
              <div>
                <div class="style-name">{{ row.name }}</div>
                <div class="style-code">{{ row.code }}</div>
              </div>
            </div>
          </template>
        </el-table-column>
        <el-table-column label="描述" min-width="240">
          <template #default="{ row }">
            <span class="style-desc">{{ row.description }}</span>
          </template>
        </el-table-column>
        <el-table-column label="Prompt 摘要" min-width="180">
          <template #default="{ row }">
            <span class="style-meta">{{ getPromptSummary(row.prompt_config) }}</span>
          </template>
        </el-table-column>
        <el-table-column label="状态" width="100">
          <template #default="{ row }">
            <el-tag :type="row.enabled ? 'success' : 'info'" size="small">
              {{ row.enabled ? "已启用" : "已禁用" }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="130" fixed="right">
          <template #default="{ row }">
            <el-button link type="primary" size="small" @click="openReferenceManager(row)">风格参考图</el-button>
          </template>
        </el-table-column>
      </el-table>
      <div v-if="styleTotal > 0" class="table-footer">
        <span class="footer-total">共 {{ styleTotal }} 条</span>
        <el-pagination
          v-model:current-page="styleCurrentPage"
          v-model:page-size="stylePageSize"
          :page-sizes="[10, 20, 50, 100]"
          :total="styleTotal"
          background
          layout="total, sizes, prev, pager, next"
          size="small"
        />
      </div>
    </div>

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

      <el-alert
        v-if="dirtyReferenceIds.size > 0"
        :title="`有 ${dirtyReferenceIds.size} 张参考图状态已修改但未保存`"
        type="warning"
        show-icon
        :closable="false"
        style="margin-bottom: 8px"
      />
      <el-table v-loading="referenceLoading" :data="pagedReferenceAssets" empty-text="暂无风格参考图">
        <el-table-column label="预览" width="120">
          <template #default="{ row }">
            <div class="preview-cell">
              <el-image
                v-if="row.preview_url"
                class="reference-preview"
                :src="row.preview_url"
                :preview-src-list="[row.preview_url]"
                fit="cover"
                preview-teleported
              />
              <span v-else>不可预览</span>
            </div>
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
            <el-select v-model="row.status" size="small" @change="markReferenceDirty(row)">
              <el-option label="草稿" value="draft" />
              <el-option label="启用" value="active" />
              <el-option label="停用" value="inactive" />
            </el-select>
          </template>
        </el-table-column>
        <el-table-column label="来源" min-width="130">
          <template #default="{ row }">
            <div>{{ row.source_name || "—" }}</div>
            <span class="field-hint">{{ row.license_name || "无授权说明" }}</span>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="230" fixed="right">
          <template #default="{ row }">
            <el-button
              link
              :type="dirtyReferenceIds.has(row.id) ? 'warning' : 'primary'"
              :loading="referenceSavingId === row.id"
              @click="saveReference(row)"
            >
              {{ dirtyReferenceIds.has(row.id) ? "保存*" : "保存" }}
            </el-button>
            <el-tooltip
              v-if="row.status === 'active'"
              content="已启用的参考图不能删除，请先停用"
              placement="top"
            >
              <span>
                <el-button link type="danger" disabled>删除</el-button>
              </span>
            </el-tooltip>
            <el-popconfirm
              v-else
              title="确认删除该风格参考图？将同时删除已上传的图片文件。"
              confirm-button-text="删除"
              cancel-button-text="取消"
              @confirm="deleteReference(row)"
            >
              <template #reference>
                <el-button link type="danger" :loading="referenceDeletingId === row.id">
                  删除
                </el-button>
              </template>
            </el-popconfirm>
          </template>
        </el-table-column>
      </el-table>
      <div v-if="referenceTotal > 0" class="table-footer">
        <span class="footer-total">共 {{ referenceTotal }} 张</span>
        <el-pagination
          v-model:current-page="referenceCurrentPage"
          v-model:page-size="referencePageSize"
          :page-sizes="[10, 20, 50, 100]"
          :total="referenceTotal"
          background
          layout="total, sizes, prev, pager, next"
          size="small"
        />
      </div>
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
  deleteStyleReferenceAsset,
  getErrorMessage,
  listStyleReferenceAssets,
  listStyleTemplates,
  updateStyleReferenceAsset,
  type StyleReferenceAsset,
  type StyleTemplate,
} from "../../api/client";
import { useLocalPagination } from "../../composables/useLocalPagination";

const styles = ref<StyleTemplate[]>([]);
const loading = ref(false);
const errorMessage = ref("");
const search = ref("");
const enabledFilter = ref("");
const referenceVisible = ref(false);
const referenceStyle = ref<StyleTemplate | null>(null);
const referenceAssets = ref<StyleReferenceAsset[]>([]);
const referenceLoading = ref(false);
const referenceUploading = ref(false);
const referenceSavingId = ref("");
const referenceDeletingId = ref("");
const referenceOriginals = new Map<string, string>();
const dirtyReferenceIds = ref<Set<string>>(new Set());

function referenceSnapshot(asset: StyleReferenceAsset): string {
  return JSON.stringify([asset.status, asset.license_name]);
}

function markReferenceDirty(asset: StyleReferenceAsset): void {
  const original = referenceOriginals.get(asset.id);
  const next = new Set(dirtyReferenceIds.value);
  if (original !== undefined && original !== referenceSnapshot(asset)) {
    next.add(asset.id);
  } else {
    next.delete(asset.id);
  }
  dirtyReferenceIds.value = next;
}

const referenceForm = reactive({
  roomFamily: "all",
  imageBase64: "",
  mimeType: "" as "" | "image/png" | "image/jpeg" | "image/webp",
  fileName: "",
  sourceName: "",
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
const {
  currentPage: styleCurrentPage,
  pageSize: stylePageSize,
  total: styleTotal,
  pagedItems: pagedStyles,
} = useLocalPagination(filteredStyles, [search, enabledFilter]);
const {
  currentPage: referenceCurrentPage,
  pageSize: referencePageSize,
  total: referenceTotal,
  pagedItems: pagedReferenceAssets,
} = useLocalPagination(referenceAssets);

function getThumbBg(code: string): string {
  let hash = 0;
  for (let i = 0; i < code.length; i++) hash = code.charCodeAt(i) + ((hash << 5) - hash);
  return thumbColors[Math.abs(hash) % thumbColors.length];
}

function getPromptSummary(pc: Record<string, unknown>): string {
  const keywords = Array.isArray(pc.style_keywords)
    ? pc.style_keywords.filter((k): k is string => typeof k === "string")
    : [];
  return keywords.length > 0 ? keywords.slice(0, 3).join(" / ") : "未配置提示词";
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
    referenceOriginals.clear();
    for (const asset of referenceAssets.value) {
      referenceOriginals.set(asset.id, referenceSnapshot(asset));
    }
    dirtyReferenceIds.value = new Set();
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
      license_name: referenceForm.licenseName || null,
    });
    referenceForm.imageBase64 = "";
    referenceForm.mimeType = "";
    referenceForm.fileName = "";
    ElMessage.success("已上传为草稿，启用后参与渲染");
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
      license_name: asset.license_name,
    });
    ElMessage.success("风格参考图状态已保存");
    referenceOriginals.set(asset.id, referenceSnapshot(asset));
    markReferenceDirty(asset);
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

async function deleteReference(asset: StyleReferenceAsset): Promise<void> {
  referenceDeletingId.value = asset.id;
  try {
    await deleteStyleReferenceAsset(asset.id);
    ElMessage.success("风格参考图已删除");
    await loadReferenceAssets();
  } catch (error) {
    ElMessage.error(getErrorMessage(error, "删除失败"));
  } finally {
    referenceDeletingId.value = "";
  }
}

async function loadStyles(): Promise<void> {
  loading.value = true;
  errorMessage.value = "";
  try { styles.value = await listStyleTemplates(); } catch (error) {
    styles.value = [];
    errorMessage.value = getErrorMessage(error, "设计风格加载失败");
  } finally { loading.value = false; }
}

onMounted(() => { void loadStyles(); });
</script>

<style scoped>
.filter-panel { margin-bottom: 0; }

.filter-row { display: flex; align-items: center; gap: 12px; }
.filter-divider { width: 1px; height: 20px; background: var(--color-border); }
.filter-spacer { flex: 1; }

.style-cell {
  display: flex;
  align-items: center;
  gap: 10px;
}
.style-swatch {
  width: 40px;
  height: 40px;
  border-radius: 6px;
  flex-shrink: 0;
  border: 1px solid var(--color-border);
}
.style-name { font-size: 14px; font-weight: 600; color: #111827; }
.style-code { font-size: 12px; color: #9CA3AF; }
.style-desc {
  font-size: 13px;
  color: #4B5563;
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
}
.style-meta {
  font-size: 12px;
  color: #9CA3AF;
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
.preview-cell {
  display: flex;
  flex-direction: column;
  gap: 4px;
  align-items: flex-start;
}
</style>
