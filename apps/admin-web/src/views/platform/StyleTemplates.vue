<script setup lang="ts">
import { computed, onMounted, reactive, ref } from "vue";
import { ElMessage, ElMessageBox } from "element-plus";
import {
  clearPlatformStyleCover,
  createPlatformStyleTemplate,
  getErrorMessage,
  listPlatformStyleTemplates,
  setPlatformStyleCover,
  updatePlatformStyleTemplate,
  type StyleTemplate,
} from "../../api/client";
import { useIdentityStore } from "../../stores/identity";
import { useLocalPagination } from "../../composables/useLocalPagination";

const identity = useIdentityStore();
const canManage = computed(() => identity.hasPermission("platform:style:manage"));

const loading = ref(false);
const errorMsg = ref("");
const rows = ref<StyleTemplate[]>([]);
const keyword = ref("");
const enabledFilter = ref("");

const filteredRows = computed(() =>
  rows.value.filter((row) => {
    const matchKeyword =
      !keyword.value ||
      row.name.toLowerCase().includes(keyword.value.trim().toLowerCase()) ||
      row.code.toLowerCase().includes(keyword.value.trim().toLowerCase());
    const matchEnabled =
      !enabledFilter.value ||
      (enabledFilter.value === "enabled" && row.enabled) ||
      (enabledFilter.value === "disabled" && !row.enabled);
    return matchKeyword && matchEnabled;
  }),
);
const {
  currentPage,
  pageSize,
  total,
  pagedItems: pagedRows,
} = useLocalPagination(filteredRows, [keyword, enabledFilter]);

async function load(): Promise<void> {
  loading.value = true;
  errorMsg.value = "";
  try {
    rows.value = await listPlatformStyleTemplates();
  } catch (error) {
    rows.value = [];
    errorMsg.value = getErrorMessage(error, "设计风格加载失败");
  } finally {
    loading.value = false;
  }
}

// ---------------------------------------------------------------------------
// 启停
// ---------------------------------------------------------------------------
const togglingId = ref("");
async function toggleEnabled(row: StyleTemplate): Promise<void> {
  const action = row.enabled ? "停用" : "启用";
  try {
    await ElMessageBox.confirm(
      `确认${action}「${row.name}」？${row.enabled ? "停用后 C 端不再展示该风格。" : ""}`,
      `${action}设计风格`,
      { confirmButtonText: action, cancelButtonText: "取消", type: "warning" },
    );
  } catch {
    return;
  }
  togglingId.value = row.id;
  try {
    await updatePlatformStyleTemplate(row.id, { enabled: !row.enabled });
    ElMessage.success(`已${action}`);
    await load();
  } catch (error) {
    ElMessage.error(getErrorMessage(error, `${action}失败`));
  } finally {
    togglingId.value = "";
  }
}

// ---------------------------------------------------------------------------
// 新建模板
// ---------------------------------------------------------------------------
const createVisible = ref(false);
const createSubmitting = ref(false);
const createForm = reactive({
  code: "",
  name: "",
  description: "",
  enabled: false,
  baseTemplateId: null as string | null,
  promptConfigJson: "",
  styleKitJson: "",
});

function openCreate(): void {
  createForm.code = "";
  createForm.name = "";
  createForm.description = "";
  createForm.enabled = false;
  createForm.baseTemplateId = null;
  createForm.promptConfigJson = "";
  createForm.styleKitJson = "";
  createVisible.value = true;
}

function parseJsonField(raw: string, label: string): Record<string, unknown> | null | undefined {
  const trimmed = raw.trim();
  if (!trimmed) return undefined;
  try {
    return JSON.parse(trimmed) as Record<string, unknown>;
  } catch {
    ElMessage.error(`${label} JSON 格式不正确`);
    return null;
  }
}

async function submitCreate(): Promise<void> {
  if (!createForm.code.trim() || !createForm.name.trim()) {
    ElMessage.error("请填写 code 与名称");
    return;
  }
  const promptConfig = parseJsonField(createForm.promptConfigJson, "Prompt");
  if (promptConfig === null) return;
  const styleKit = parseJsonField(createForm.styleKitJson, "StyleKit");
  if (styleKit === null) return;
  createSubmitting.value = true;
  try {
    await createPlatformStyleTemplate({
      code: createForm.code.trim(),
      name: createForm.name.trim(),
      description: createForm.description.trim(),
      enabled: createForm.enabled,
      prompt_config: promptConfig ?? {},
      base_template_id: createForm.baseTemplateId || null,
      style_kit_config: styleKit ?? null,
    });
    ElMessage.success("设计风格已创建");
    createVisible.value = false;
    await load();
  } catch (error) {
    ElMessage.error(getErrorMessage(error, "创建失败"));
  } finally {
    createSubmitting.value = false;
  }
}

// ---------------------------------------------------------------------------
// 编辑模板配置（名称/描述/启用/Prompt/StyleKit）
// ---------------------------------------------------------------------------
const editVisible = ref(false);
const editSubmitting = ref(false);
const editStyle = ref<StyleTemplate | null>(null);
const editForm = reactive({
  name: "",
  description: "",
  enabled: false,
  promptConfigJson: "",
  styleKitJson: "",
});

function openEdit(row: StyleTemplate): void {
  editStyle.value = row;
  editForm.name = row.name;
  editForm.description = row.description;
  editForm.enabled = row.enabled;
  editForm.promptConfigJson = JSON.stringify(row.prompt_config ?? {}, null, 2);
  editForm.styleKitJson = row.style_kit_config
    ? JSON.stringify(row.style_kit_config, null, 2)
    : "";
  editVisible.value = true;
}

async function submitEdit(): Promise<void> {
  const style = editStyle.value;
  if (!style) return;
  if (!editForm.name.trim()) {
    ElMessage.error("请填写名称");
    return;
  }
  const promptConfig = parseJsonField(editForm.promptConfigJson, "Prompt");
  if (promptConfig === null) return;
  const styleKit = parseJsonField(editForm.styleKitJson, "StyleKit");
  if (styleKit === null) return;
  editSubmitting.value = true;
  try {
    await updatePlatformStyleTemplate(style.id, {
      name: editForm.name.trim(),
      description: editForm.description,
      enabled: editForm.enabled,
      prompt_config: promptConfig ?? null,
      style_kit_config: styleKit ?? null,
    });
    ElMessage.success("设计风格已保存");
    editVisible.value = false;
    await load();
  } catch (error) {
    ElMessage.error(getErrorMessage(error, "保存失败"));
  } finally {
    editSubmitting.value = false;
  }
}

// ---------------------------------------------------------------------------
// 封面上传 / 替换 / 清除
// ---------------------------------------------------------------------------
const coverVisible = ref(false);
const coverStyle = ref<StyleTemplate | null>(null);
const coverSubmitting = ref(false);
const coverClearing = ref(false);
const coverForm = reactive({
  imageBase64: "",
  mimeType: "" as "" | "image/png" | "image/jpeg" | "image/webp",
  fileName: "",
  sourceName: "",
  licenseName: "",
});

function openCover(row: StyleTemplate): void {
  coverStyle.value = row;
  coverForm.imageBase64 = "";
  coverForm.mimeType = "";
  coverForm.fileName = "";
  coverForm.sourceName = "";
  coverForm.licenseName = "";
  coverVisible.value = true;
}

function handleCoverFile(event: Event): void {
  const input = event.target as HTMLInputElement;
  const file = input.files?.[0];
  coverForm.imageBase64 = "";
  coverForm.mimeType = "";
  coverForm.fileName = "";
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
    coverForm.imageBase64 = result.split(",", 2)[1] ?? "";
    coverForm.mimeType = file.type as "image/png" | "image/jpeg" | "image/webp";
    coverForm.fileName = file.name;
  };
  reader.onerror = () => ElMessage.error("图片读取失败");
  reader.readAsDataURL(file);
}

function isConflict(error: unknown): boolean {
  return (
    typeof error === "object" &&
    error !== null &&
    (error as { status?: number }).status === 409
  );
}

async function submitCover(): Promise<void> {
  const style = coverStyle.value;
  if (!style) return;
  if (!coverForm.imageBase64 || !coverForm.mimeType) {
    ElMessage.error("请选择图片文件");
    return;
  }
  if (!coverForm.licenseName.trim()) {
    ElMessage.error("请填写版权/授权声明");
    return;
  }
  const isReplace = Boolean(style.cover_content_hash);
  try {
    await ElMessageBox.confirm(
      isReplace
        ? `确认替换「${style.name}」的全局封面？旧封面将进入延迟清理。`
        : `确认为「${style.name}」设置全局封面？`,
      isReplace ? "替换封面" : "设置封面",
      { confirmButtonText: "确认", cancelButtonText: "取消", type: "warning" },
    );
  } catch {
    return;
  }
  coverSubmitting.value = true;
  try {
    await setPlatformStyleCover(style.id, {
      image_base64: coverForm.imageBase64,
      mime_type: coverForm.mimeType,
      expected_cover_content_hash: style.cover_content_hash ?? null,
      source_name: coverForm.sourceName || null,
      license_name: coverForm.licenseName.trim(),
    });
    ElMessage.success(isReplace ? "封面已替换" : "封面已设置");
    coverVisible.value = false;
    await load();
  } catch (error) {
    if (isConflict(error)) {
      ElMessage.error("封面已被其他管理员更新，请刷新后重试");
      await load();
      coverVisible.value = false;
    } else {
      ElMessage.error(getErrorMessage(error, "封面保存失败"));
    }
  } finally {
    coverSubmitting.value = false;
  }
}

async function clearCover(): Promise<void> {
  const style = coverStyle.value;
  if (!style || !style.cover_content_hash) return;
  try {
    await ElMessageBox.confirm(
      `确认清除「${style.name}」的全局封面？清除后 C 端不再展示封面图。`,
      "清除封面",
      { confirmButtonText: "清除", cancelButtonText: "取消", type: "warning" },
    );
  } catch {
    return;
  }
  coverClearing.value = true;
  try {
    await clearPlatformStyleCover(style.id, style.cover_content_hash);
    ElMessage.success("封面已清除");
    coverVisible.value = false;
    await load();
  } catch (error) {
    if (isConflict(error)) {
      ElMessage.error("封面已被其他管理员更新，请刷新后重试");
      await load();
      coverVisible.value = false;
    } else {
      ElMessage.error(getErrorMessage(error, "封面清除失败"));
    }
  } finally {
    coverClearing.value = false;
  }
}

onMounted(() => {
  void load();
});
</script>

<template>
  <div class="ops-page">
    <el-alert
      title="全局设计风格与封面归平台统一管理，面向 C 端公开。封面上传需提供版权/授权声明，替换与清除采用内容指纹 CAS 防止并发覆盖。"
      type="info"
      show-icon
      :closable="false"
    />
    <el-alert v-if="errorMsg" :title="errorMsg" type="error" show-icon @close="errorMsg = ''" />

    <section class="content-panel filter-panel">
      <div class="filter-bar">
        <el-input
          v-model="keyword"
          clearable
          placeholder="搜索名称或 code"
          style="width: 240px"
        />
        <el-select v-model="enabledFilter" clearable placeholder="状态" style="width: 140px">
          <el-option label="已启用" value="enabled" />
          <el-option label="已禁用" value="disabled" />
        </el-select>
        <el-button type="primary" @click="load">查询</el-button>
        <el-button
          v-if="canManage"
          type="primary"
          class="create-button"
          @click="openCreate"
        >
          新建设计风格
        </el-button>
      </div>
    </section>

    <section class="content-panel">
      <el-table
        :data="pagedRows"
        v-loading="loading"
        class="data-table"
        empty-text="暂无设计风格"
        style="width: 100%"
      >
        <el-table-column label="封面" width="110">
          <template #default="{ row }">
            <el-image
              v-if="row.cover_image_url"
              class="cover-preview"
              :src="row.cover_image_url"
              :preview-src-list="[row.cover_image_url]"
              fit="cover"
              preview-teleported
            />
            <span v-else class="no-cover">未设置</span>
          </template>
        </el-table-column>
        <el-table-column label="设计风格" min-width="180">
          <template #default="{ row }">
            <div class="style-name">{{ row.name }}</div>
            <span class="code-text">{{ row.code }}</span>
          </template>
        </el-table-column>
        <el-table-column label="描述" min-width="220">
          <template #default="{ row }">
            <span class="desc-text">{{ row.description || "—" }}</span>
          </template>
        </el-table-column>
        <el-table-column label="封面指纹" min-width="150">
          <template #default="{ row }">
            <span v-if="row.cover_content_hash" class="hash-text" :title="row.cover_content_hash">
              {{ row.cover_content_hash.slice(0, 12) }}…
            </span>
            <span v-else class="no-cover">—</span>
          </template>
        </el-table-column>
        <el-table-column label="状态" width="100">
          <template #default="{ row }">
            <el-tag :type="row.enabled ? 'success' : 'info'" size="small" disable-transitions>
              {{ row.enabled ? "已启用" : "已禁用" }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="300" fixed="right">
          <template #default="{ row }">
            <template v-if="canManage">
              <el-button link type="primary" size="small" @click="openEdit(row)">
                编辑
              </el-button>
              <el-button link type="primary" size="small" @click="openCover(row)">
                {{ row.cover_content_hash ? "替换封面" : "设置封面" }}
              </el-button>
              <el-button
                link
                :type="row.enabled ? 'warning' : 'success'"
                size="small"
                :loading="togglingId === row.id"
                @click="toggleEnabled(row)"
              >
                {{ row.enabled ? "停用" : "启用" }}
              </el-button>
            </template>
            <span v-else class="no-cover">只读</span>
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
    </section>

    <!-- 新建 -->
    <el-dialog v-model="createVisible" title="新建设计风格" width="640px">
      <el-form label-position="top">
        <el-form-item label="风格 code" required>
          <el-input v-model="createForm.code" placeholder="例如 french_retro（小写字母/数字/下划线）" />
        </el-form-item>
        <el-form-item label="名称" required>
          <el-input v-model="createForm.name" placeholder="例如 法式复古" />
        </el-form-item>
        <el-form-item label="描述">
          <el-input v-model="createForm.description" type="textarea" :rows="3" />
        </el-form-item>
        <el-form-item label="基底模板">
          <el-select v-model="createForm.baseTemplateId" clearable placeholder="默认基底（不选则用首个默认风格）">
            <el-option
              v-for="option in rows"
              :key="option.id"
              :label="`${option.name}（${option.code}）`"
              :value="option.id"
            />
          </el-select>
          <span class="field-hint">以基底风格的 StyleKit 为起点复制</span>
        </el-form-item>
        <el-form-item label="Prompt JSON">
          <el-input v-model="createForm.promptConfigJson" type="textarea" :rows="6" class="json-textarea" placeholder='{"style_keywords":[],"material_keywords":[],"lighting":"","negative_prompt":""}' />
        </el-form-item>
        <el-form-item label="StyleKit JSON（可选，覆盖基底）">
          <el-input v-model="createForm.styleKitJson" type="textarea" :rows="4" class="json-textarea" placeholder="留空则沿用基底 StyleKit" />
        </el-form-item>
        <el-form-item label="立即启用">
          <el-switch v-model="createForm.enabled" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="createVisible = false">取消</el-button>
        <el-button type="primary" :loading="createSubmitting" @click="submitCreate">创建</el-button>
      </template>
    </el-dialog>

    <!-- 编辑模板配置 -->
    <el-dialog v-model="editVisible" :title="`编辑「${editStyle?.name ?? ''}」配置`" width="720px">
      <el-form v-if="editStyle" label-position="top">
        <el-form-item label="模板 code">
          <span class="code-text">{{ editStyle.code }}</span>
        </el-form-item>
        <el-form-item label="名称" required>
          <el-input v-model="editForm.name" />
        </el-form-item>
        <el-form-item label="描述">
          <el-input v-model="editForm.description" type="textarea" :rows="3" />
        </el-form-item>
        <el-form-item label="启用状态">
          <el-switch v-model="editForm.enabled" />
        </el-form-item>
        <el-form-item label="Prompt JSON">
          <el-input v-model="editForm.promptConfigJson" type="textarea" :rows="8" class="json-textarea" />
        </el-form-item>
        <el-form-item label="StyleKit JSON（可选，整体替换）">
          <el-input v-model="editForm.styleKitJson" type="textarea" :rows="5" class="json-textarea" placeholder="留空则不修改 StyleKit" />
          <span class="field-hint">当前 StyleKit revision：{{ editStyle.style_kit_revision ?? "—" }}</span>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="editVisible = false">取消</el-button>
        <el-button type="primary" :loading="editSubmitting" @click="submitEdit">保存修改</el-button>
      </template>
    </el-dialog>

    <!-- 封面管理 -->
    <el-dialog
      v-model="coverVisible"
      :title="`${coverStyle?.name ?? ''} · 全局封面`"
      width="560px"
    >
      <div v-if="coverStyle" class="cover-current">
        <div class="cover-current-preview">
          <el-image
            v-if="coverStyle.cover_image_url"
            class="cover-current-image"
            :src="coverStyle.cover_image_url"
            :preview-src-list="[coverStyle.cover_image_url]"
            fit="cover"
            preview-teleported
          />
          <span v-else class="no-cover">当前未设置封面</span>
        </div>
        <div v-if="coverStyle.cover_content_hash" class="cover-current-meta">
          <span class="hash-text">当前指纹：{{ coverStyle.cover_content_hash }}</span>
        </div>
      </div>

      <el-form label-position="top" class="cover-form">
        <el-form-item label="图片文件" required>
          <input
            class="file-input"
            type="file"
            accept="image/png,image/jpeg,image/webp"
            @change="handleCoverFile"
          />
          <span class="field-hint">
            {{ coverForm.fileName || "PNG/JPEG/WebP，最大 10 MiB，边长 256–8192 px" }}
          </span>
        </el-form-item>
        <el-form-item label="来源名称">
          <el-input v-model.trim="coverForm.sourceName" placeholder="例如 品牌官方案例" />
        </el-form-item>
        <el-form-item label="版权/授权声明" required>
          <el-input v-model.trim="coverForm.licenseName" placeholder="合同、图库或版权说明（必填）" />
        </el-form-item>
      </el-form>

      <template #footer>
        <el-button
          v-if="coverStyle?.cover_content_hash && canManage"
          type="danger"
          plain
          :loading="coverClearing"
          @click="clearCover"
        >
          清除封面
        </el-button>
        <el-button @click="coverVisible = false">取消</el-button>
        <el-button
          v-if="canManage"
          type="primary"
          :loading="coverSubmitting"
          :disabled="!coverForm.imageBase64"
          @click="submitCover"
        >
          {{ coverStyle?.cover_content_hash ? "替换封面" : "设置封面" }}
        </el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.filter-panel { margin-bottom: 0; }
.cover-preview {
  width: 72px;
  height: 56px;
  border-radius: var(--radius-sm, 4px);
}
.cover-current {
  margin-bottom: 12px;
}
.cover-current-preview { margin-bottom: 8px; }
.cover-current-image {
  width: 200px;
  height: 130px;
  border-radius: var(--radius-sm, 4px);
}
.cover-current-meta { font-size: 12px; }
.style-name { font-size: 14px; font-weight: 600; }
.hash-text {
  font-family: var(--font-mono, monospace);
  font-size: 12px;
}
.no-cover { font-size: 12px; }
.desc-text { font-size: 13px; }
.cover-form { margin-top: 8px; }
.file-input { max-width: 320px; }
.json-textarea :deep(textarea) {
  font-family: var(--font-mono, monospace);
  font-size: 12px;
}
.field-hint {
  margin-left: 8px;
  font-size: 11px;
}
</style>
