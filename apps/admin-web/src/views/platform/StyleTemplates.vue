<script setup lang="ts">
import { computed, onMounted, reactive, ref } from "vue";
import { ElMessage, ElMessageBox } from "element-plus";
import {
  clearPlatformStyleCover,
  createPlatformStyleTemplate,
  getErrorMessage,
  listPlatformStyleTemplates,
  previewPlatformStylePrompt,
  setPlatformStyleCover,
  updatePlatformStyleTemplate,
  type StylePromptPreviewResponse,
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

type JsonObject = Record<string, unknown>;
type LightingType = "ambient" | "directional" | "point" | "spot";
type LightingPlacement = "ceiling_center" | "wall_wash" | "corner_fill";

interface StyleConfigFields {
  styleKeywords: string;
  materialKeywords: string;
  lighting: string;
  negativePrompt: string;
  floorTags: string;
  wallTags: string;
  ceilingTags: string;
  primaryType: LightingType;
  colorTemperatureK: number;
  intensity: number;
  placement: LightingPlacement;
}

function emptyConfigFields(): StyleConfigFields {
  return {
    styleKeywords: "",
    materialKeywords: "",
    lighting: "",
    negativePrompt: "",
    floorTags: "",
    wallTags: "",
    ceilingTags: "",
    primaryType: "ambient",
    colorTemperatureK: 4000,
    intensity: 1,
    placement: "ceiling_center",
  };
}

function cloneObject(value: unknown): JsonObject | null {
  if (typeof value !== "object" || value === null || Array.isArray(value)) return null;
  return JSON.parse(JSON.stringify(value)) as JsonObject;
}

function nestedRecord(value: unknown): JsonObject {
  return cloneObject(value) ?? {};
}

function joinedStrings(value: unknown): string {
  return Array.isArray(value)
    ? value.filter((item): item is string => typeof item === "string").join("、")
    : "";
}

function splitStrings(value: string): string[] {
  return value
    .split(/[，,、\n]/)
    .map((item) => item.trim())
    .filter(Boolean);
}

function parsePreviewSceneSpec(value: string): JsonObject | undefined {
  if (!value.trim()) return undefined;
  const parsed: unknown = JSON.parse(value);
  if (typeof parsed !== "object" || parsed === null || Array.isArray(parsed)) {
    throw new Error("冻结 SceneSpec 必须是 JSON 对象");
  }
  return parsed as JsonObject;
}

function fieldsFromConfig(prompt: JsonObject, kit: JsonObject | null): StyleConfigFields {
  const fields = emptyConfigFields();
  fields.styleKeywords = joinedStrings(prompt.style_keywords);
  fields.materialKeywords = joinedStrings(prompt.material_keywords);
  fields.lighting = typeof prompt.lighting === "string" ? prompt.lighting : "";
  fields.negativePrompt =
    typeof prompt.negative_prompt === "string" ? prompt.negative_prompt : "";
  if (!kit) return fields;

  const slots = nestedRecord(kit.material_slots);
  fields.floorTags = joinedStrings(nestedRecord(slots.floor).tags);
  fields.wallTags = joinedStrings(nestedRecord(slots.wall).tags);
  fields.ceilingTags = joinedStrings(nestedRecord(slots.ceiling).tags);
  const rig = nestedRecord(kit.lighting_rig);
  if (["ambient", "directional", "point", "spot"].includes(String(rig.primary_type))) {
    fields.primaryType = rig.primary_type as LightingType;
  }
  if (typeof rig.color_temperature_k === "number") {
    fields.colorTemperatureK = rig.color_temperature_k;
  }
  if (typeof rig.intensity === "number") fields.intensity = rig.intensity;
  if (["ceiling_center", "wall_wash", "corner_fill"].includes(String(rig.placement))) {
    fields.placement = rig.placement as LightingPlacement;
  }
  return fields;
}

function buildPromptConfig(source: JsonObject, fields: StyleConfigFields): JsonObject {
  return {
    ...source,
    style_keywords: splitStrings(fields.styleKeywords),
    material_keywords: splitStrings(fields.materialKeywords),
    lighting: fields.lighting.trim(),
    negative_prompt: fields.negativePrompt.trim(),
  };
}

function buildStyleKit(source: JsonObject | null, fields: StyleConfigFields): JsonObject | null {
  if (!source) return null;
  const result = cloneObject(source) ?? {};
  const slots = nestedRecord(result.material_slots);
  for (const [key, tags] of [
    ["floor", fields.floorTags],
    ["wall", fields.wallTags],
    ["ceiling", fields.ceilingTags],
  ] as const) {
    slots[key] = { ...nestedRecord(slots[key]), tags: splitStrings(tags) };
  }
  result.material_slots = slots;
  result.lighting_rig = {
    ...nestedRecord(result.lighting_rig),
    primary_type: fields.primaryType,
    color_temperature_k: fields.colorTemperatureK,
    intensity: fields.intensity,
    placement: fields.placement,
  };
  return result;
}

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
  config: emptyConfigFields(),
});
const createPromptSource = ref<JsonObject>({});
const createStyleKitSource = ref<JsonObject | null>(null);
const createPreview = ref<StylePromptPreviewResponse | null>(null);
const createPreviewLoading = ref(false);
const createPreviewSceneSpec = ref("");

function openCreate(): void {
  createForm.code = "";
  createForm.name = "";
  createForm.description = "";
  createForm.enabled = false;
  createForm.baseTemplateId = null;
  createPromptSource.value = {};
  createStyleKitSource.value = cloneObject(rows.value[0]?.style_kit_config);
  createPreviewSceneSpec.value = "";
  Object.assign(
    createForm.config,
    fieldsFromConfig(createPromptSource.value, createStyleKitSource.value),
  );
  createPreview.value = null;
  createVisible.value = true;
}

function applyCreateBase(templateId: string | null): void {
  const base = rows.value.find((row) => row.id === templateId) ?? rows.value[0];
  createStyleKitSource.value = cloneObject(base?.style_kit_config);
  const next = fieldsFromConfig(createPromptSource.value, createStyleKitSource.value);
  Object.assign(createForm.config, {
    floorTags: next.floorTags,
    wallTags: next.wallTags,
    ceilingTags: next.ceilingTags,
    primaryType: next.primaryType,
    colorTemperatureK: next.colorTemperatureK,
    intensity: next.intensity,
    placement: next.placement,
  });
  createPreview.value = null;
}

async function refreshCreatePreview(): Promise<void> {
  if (!createForm.name.trim()) {
    ElMessage.error("请先填写名称");
    return;
  }
  createPreviewLoading.value = true;
  try {
    createPreview.value = await previewPlatformStylePrompt({
      style_name: createForm.name.trim(),
      prompt_config: buildPromptConfig(createPromptSource.value, createForm.config),
      style_kit_config: buildStyleKit(createStyleKitSource.value, createForm.config),
      scene_spec: parsePreviewSceneSpec(createPreviewSceneSpec.value),
    });
  } catch (error) {
    ElMessage.error(getErrorMessage(error, "提示词预览失败"));
  } finally {
    createPreviewLoading.value = false;
  }
}

async function submitCreate(): Promise<void> {
  if (!createForm.code.trim() || !createForm.name.trim()) {
    ElMessage.error("请填写 code 与名称");
    return;
  }
  const promptConfig = buildPromptConfig(createPromptSource.value, createForm.config);
  const styleKit = buildStyleKit(createStyleKitSource.value, createForm.config);
  createSubmitting.value = true;
  try {
    await createPlatformStyleTemplate({
      code: createForm.code.trim(),
      name: createForm.name.trim(),
      description: createForm.description.trim(),
      enabled: createForm.enabled,
      prompt_config: promptConfig,
      base_template_id: createForm.baseTemplateId || null,
      style_kit_config: styleKit,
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
  config: emptyConfigFields(),
});
const editPromptSource = ref<JsonObject>({});
const editStyleKitSource = ref<JsonObject | null>(null);
const editBaselinePreview = ref<StylePromptPreviewResponse | null>(null);
const editDraftPreview = ref<StylePromptPreviewResponse | null>(null);
const editPreviewLoading = ref(false);
const editPreviewSceneSpec = ref("");
const editBaselineSceneSpec = ref("");
const editPreviewChanged = computed(() => {
  if (!editBaselinePreview.value || !editDraftPreview.value) return false;
  return (
    editBaselinePreview.value.prompt !== editDraftPreview.value.prompt ||
    editBaselinePreview.value.negative_prompt !== editDraftPreview.value.negative_prompt
  );
});
const editUnknownPromptConfig = computed(() => Object.fromEntries(
  Object.entries(editPromptSource.value).filter(([key]) => ![
    "style_keywords",
    "material_keywords",
    "lighting",
    "negative_prompt",
  ].includes(key)),
));
const editHasUnknownPromptConfig = computed(
  () => Object.keys(editUnknownPromptConfig.value).length > 0,
);

function openEdit(row: StyleTemplate): void {
  editStyle.value = row;
  editForm.name = row.name;
  editForm.description = row.description;
  editForm.enabled = row.enabled;
  editPromptSource.value = cloneObject(row.prompt_config) ?? {};
  editStyleKitSource.value = cloneObject(row.style_kit_config);
  Object.assign(editForm.config, fieldsFromConfig(editPromptSource.value, editStyleKitSource.value));
  editBaselinePreview.value = null;
  editDraftPreview.value = null;
  editPreviewSceneSpec.value = "";
  editBaselineSceneSpec.value = "";
  editVisible.value = true;
  void refreshEditPreview(true);
}

async function refreshEditPreview(resetBaseline = false): Promise<void> {
  const style = editStyle.value;
  if (!style) return;
  editPreviewLoading.value = true;
  try {
    const sceneSpecText = editPreviewSceneSpec.value.trim();
    const sceneSpec = parsePreviewSceneSpec(sceneSpecText);
    const draft = await previewPlatformStylePrompt({
      style_name: editForm.name.trim() || style.name,
      prompt_config: buildPromptConfig(editPromptSource.value, editForm.config),
      style_kit_config: buildStyleKit(editStyleKitSource.value, editForm.config),
      scene_spec: sceneSpec,
    });
    if (
      resetBaseline
      || !editBaselinePreview.value
      || editBaselineSceneSpec.value !== sceneSpecText
    ) {
      editBaselinePreview.value = await previewPlatformStylePrompt({
        style_name: style.name,
        prompt_config: style.prompt_config,
        style_kit_config: style.style_kit_config,
        scene_spec: sceneSpec,
      });
      editBaselineSceneSpec.value = sceneSpecText;
    }
    editDraftPreview.value = draft;
  } catch (error) {
    ElMessage.error(getErrorMessage(error, "提示词预览失败"));
  } finally {
    editPreviewLoading.value = false;
  }
}

async function submitEdit(): Promise<void> {
  const style = editStyle.value;
  if (!style) return;
  if (!editForm.name.trim()) {
    ElMessage.error("请填写名称");
    return;
  }
  const promptConfig = buildPromptConfig(editPromptSource.value, editForm.config);
  const styleKit = buildStyleKit(editStyleKitSource.value, editForm.config);
  editSubmitting.value = true;
  try {
    await updatePlatformStyleTemplate(style.id, {
      name: editForm.name.trim(),
      description: editForm.description,
      enabled: editForm.enabled,
      prompt_config: promptConfig,
      style_kit_config: styleKit,
    });
    ElMessage.success("设计风格已保存，仅对保存后创建的新任务生效");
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
    <el-dialog v-model="createVisible" title="新建设计风格" width="900px">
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
          <el-select
            v-model="createForm.baseTemplateId"
            clearable
            placeholder="默认基底（不选则用首个默认风格）"
            @change="applyCreateBase"
          >
            <el-option
              v-for="option in rows"
              :key="option.id"
              :label="`${option.name}（${option.code}）`"
              :value="option.id"
            />
          </el-select>
          <span class="field-hint">以基底风格的 StyleKit 为起点复制</span>
        </el-form-item>
        <div class="config-section">
          <h3>风格文字</h3>
          <p>多个词使用逗号或顿号分隔。全局材质用于兼容，地、墙、顶优先使用下方配置。</p>
          <div class="form-grid form-grid--two">
            <el-form-item label="风格关键词">
              <el-input v-model="createForm.config.styleKeywords" placeholder="现代、简约、通透" />
            </el-form-item>
            <el-form-item label="全局材质关键词">
              <el-input v-model="createForm.config.materialKeywords" placeholder="微水泥、浅色木饰面" />
            </el-form-item>
            <el-form-item label="兼容灯光描述">
              <el-input v-model="createForm.config.lighting" placeholder="明亮自然光" />
            </el-form-item>
            <el-form-item label="负向约束">
              <el-input v-model="createForm.config.negativePrompt" placeholder="复杂装饰、杂乱陈设" />
            </el-form-item>
          </div>
        </div>
        <div class="config-section">
          <h3>分表面材质</h3>
          <p>这些内容表达风格偏好，不代表已经绑定具体商品或贴图。</p>
          <div class="form-grid form-grid--three">
            <el-form-item label="地面">
              <el-input v-model="createForm.config.floorTags" placeholder="微水泥、浅色" />
            </el-form-item>
            <el-form-item label="墙面">
              <el-input v-model="createForm.config.wallTags" placeholder="中性色、哑光" />
            </el-form-item>
            <el-form-item label="天花">
              <el-input v-model="createForm.config.ceilingTags" placeholder="白色、简洁" />
            </el-form-item>
          </div>
        </div>
        <div class="config-section">
          <h3>结构化灯光</h3>
          <div class="form-grid form-grid--four">
            <el-form-item label="主光类型">
              <el-select v-model="createForm.config.primaryType">
                <el-option label="环境光" value="ambient" />
                <el-option label="方向光" value="directional" />
                <el-option label="点光" value="point" />
                <el-option label="聚光" value="spot" />
              </el-select>
            </el-form-item>
            <el-form-item label="色温（K）">
              <el-input-number v-model="createForm.config.colorTemperatureK" :min="1000" :max="10000" :step="100" controls-position="right" />
            </el-form-item>
            <el-form-item label="强度（0–2）">
              <el-input-number v-model="createForm.config.intensity" :min="0" :max="2" :step="0.05" controls-position="right" />
            </el-form-item>
            <el-form-item label="布光位置">
              <el-select v-model="createForm.config.placement">
                <el-option label="顶面中心" value="ceiling_center" />
                <el-option label="洗墙" value="wall_wash" />
                <el-option label="角部补光" value="corner_fill" />
              </el-select>
            </el-form-item>
          </div>
        </div>
        <el-form-item label="冻结 SceneSpec JSON（选填）">
          <el-input
            v-model="createPreviewSceneSpec"
            type="textarea"
            :rows="4"
            placeholder="从已获授权的渲染任务详情复制；填写后生成完整候选提示词"
          />
        </el-form-item>
        <div class="preview-actions">
          <el-button :loading="createPreviewLoading" @click="refreshCreatePreview">预览提示词</el-button>
          <span>预览不创建任务、不扣额度，也不会调用渲染供应商。</span>
        </div>
        <div v-if="createPreview" class="prompt-preview">
          <el-alert
            v-for="warning in createPreview.warnings"
            :key="warning"
            :title="warning"
            type="warning"
            show-icon
            :closable="false"
          />
          <div class="preview-meta">
            {{ createPreview.context_mode === "frozen_scene" ? "冻结场景完整预览" : "无场景上下文" }}
            · {{ createPreview.room_type }}
            · {{ createPreview.prompt_template_version }}
            · {{ createPreview.style_kit_compiler_version }}
            <template v-if="createPreview.scene_spec_content_hash">
              · scene {{ createPreview.scene_spec_content_hash.slice(0, 16) }}…
              · camera {{ createPreview.camera_hash }}
            </template>
          </div>
          <pre>{{ createPreview.prompt }}</pre>
          <strong>负向约束</strong>
          <pre>{{ createPreview.negative_prompt }}</pre>
        </div>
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
    <el-dialog v-model="editVisible" :title="`编辑「${editStyle?.name ?? ''}」配置`" width="900px">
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
        <el-alert
          title="保存后的配置仅对新创建的渲染任务生效；排队、重试和历史任务继续使用已冻结配置。"
          type="info"
          show-icon
          :closable="false"
        />
        <el-collapse v-if="editHasUnknownPromptConfig" class="legacy-config">
          <el-collapse-item title="查看已保留的未识别字段" name="legacy-prompt-config">
            <pre>{{ JSON.stringify(editUnknownPromptConfig, null, 2) }}</pre>
          </el-collapse-item>
        </el-collapse>
        <div class="config-identity">
          <span>StyleKit revision：{{ editStyle.style_kit_revision ?? "—" }}</span>
          <span :title="editStyle.style_kit_content_hash ?? ''">配置指纹：{{ editStyle.style_kit_content_hash?.slice(0, 16) ?? "—" }}<template v-if="editStyle.style_kit_content_hash">…</template></span>
        </div>
        <el-alert
          v-for="warning in editStyle.prompt_config_warnings"
          :key="warning"
          :title="warning"
          type="warning"
          show-icon
          :closable="false"
        />
        <div class="config-section">
          <h3>风格文字</h3>
          <p>多个词使用逗号或顿号分隔。未识别的存量字段会原样保留并显示警告。</p>
          <div class="form-grid form-grid--two">
            <el-form-item label="风格关键词">
              <el-input v-model="editForm.config.styleKeywords" />
            </el-form-item>
            <el-form-item label="全局材质关键词">
              <el-input v-model="editForm.config.materialKeywords" />
            </el-form-item>
            <el-form-item label="兼容灯光描述">
              <el-input v-model="editForm.config.lighting" />
            </el-form-item>
            <el-form-item label="负向约束">
              <el-input v-model="editForm.config.negativePrompt" />
            </el-form-item>
          </div>
        </div>
        <div class="config-section">
          <h3>分表面材质</h3>
          <p>分表面配置优先于全局材质词，并且只作用于对应表面。</p>
          <div class="form-grid form-grid--three">
            <el-form-item label="地面">
              <el-input v-model="editForm.config.floorTags" />
            </el-form-item>
            <el-form-item label="墙面">
              <el-input v-model="editForm.config.wallTags" />
            </el-form-item>
            <el-form-item label="天花">
              <el-input v-model="editForm.config.ceilingTags" />
            </el-form-item>
          </div>
        </div>
        <div class="config-section">
          <h3>结构化灯光</h3>
          <div class="form-grid form-grid--four">
            <el-form-item label="主光类型">
              <el-select v-model="editForm.config.primaryType">
                <el-option label="环境光" value="ambient" />
                <el-option label="方向光" value="directional" />
                <el-option label="点光" value="point" />
                <el-option label="聚光" value="spot" />
              </el-select>
            </el-form-item>
            <el-form-item label="色温（K）">
              <el-input-number v-model="editForm.config.colorTemperatureK" :min="1000" :max="10000" :step="100" controls-position="right" />
            </el-form-item>
            <el-form-item label="强度（0–2）">
              <el-input-number v-model="editForm.config.intensity" :min="0" :max="2" :step="0.05" controls-position="right" />
            </el-form-item>
            <el-form-item label="布光位置">
              <el-select v-model="editForm.config.placement">
                <el-option label="顶面中心" value="ceiling_center" />
                <el-option label="洗墙" value="wall_wash" />
                <el-option label="角部补光" value="corner_fill" />
              </el-select>
            </el-form-item>
          </div>
        </div>
        <el-form-item label="冻结 SceneSpec JSON（选填）">
          <el-input
            v-model="editPreviewSceneSpec"
            type="textarea"
            :rows="4"
            placeholder="从已获授权的渲染任务详情复制；填写后比较同一冻结场景的完整提示词"
          />
        </el-form-item>
        <div class="preview-actions">
          <el-button :loading="editPreviewLoading" @click="refreshEditPreview(false)">刷新预览与差异</el-button>
          <el-tag v-if="editDraftPreview" :type="editPreviewChanged ? 'warning' : 'success'" size="small">
            {{ editPreviewChanged ? "提示词已变化" : "与保存前一致" }}
          </el-tag>
          <span>候选预览只读；实际生效内容仍以新任务冻结快照和实发调用记录为准。</span>
        </div>
        <div v-if="editDraftPreview" class="prompt-preview">
          <el-alert
            v-for="warning in editDraftPreview.warnings"
            :key="warning"
            :title="warning"
            type="warning"
            show-icon
            :closable="false"
          />
          <div class="preview-meta">
            {{ editDraftPreview.context_mode === "frozen_scene" ? "冻结场景完整预览" : "无场景上下文" }}
            · {{ editDraftPreview.room_type }}
            · {{ editDraftPreview.prompt_template_version }}
            · {{ editDraftPreview.style_kit_compiler_version }}
            · {{ editDraftPreview.prompt_template_hash.slice(0, 16) }}…
            <template v-if="editDraftPreview.scene_spec_content_hash">
              · scene {{ editDraftPreview.scene_spec_content_hash.slice(0, 16) }}…
              · camera {{ editDraftPreview.camera_hash }}
            </template>
          </div>
          <div class="preview-columns">
            <div>
              <strong>保存前</strong>
              <pre>{{ editBaselinePreview?.prompt }}</pre>
            </div>
            <div>
              <strong>当前表单</strong>
              <pre>{{ editDraftPreview.prompt }}</pre>
            </div>
          </div>
          <strong>当前负向约束</strong>
          <pre>{{ editDraftPreview.negative_prompt }}</pre>
        </div>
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
.field-hint {
  margin-left: 8px;
  font-size: 11px;
}
.config-section {
  margin: 16px 0;
  padding: 16px;
  border: 1px solid var(--border-color, #e4e7ed);
  border-radius: var(--radius-sm, 4px);
  background: var(--surface-muted, #fafafa);
}
.config-section h3 {
  margin: 0 0 4px;
  font-size: 14px;
}
.config-section p {
  margin: 0 0 14px;
  color: var(--text-secondary, #606266);
  font-size: 12px;
}
.form-grid {
  display: grid;
  gap: 0 16px;
}
.form-grid--two { grid-template-columns: repeat(2, minmax(0, 1fr)); }
.form-grid--three { grid-template-columns: repeat(3, minmax(0, 1fr)); }
.form-grid--four { grid-template-columns: repeat(4, minmax(0, 1fr)); }
.form-grid :deep(.el-select),
.form-grid :deep(.el-input-number) { width: 100%; }
.config-identity,
.preview-actions {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 10px;
  margin: 12px 0;
  color: var(--text-secondary, #606266);
  font-size: 12px;
}
.config-identity {
  font-family: var(--font-mono, monospace);
}
.prompt-preview {
  margin: 12px 0 16px;
  padding: 14px;
  border: 1px solid var(--border-color, #e4e7ed);
  border-radius: var(--radius-sm, 4px);
  background: var(--surface-muted, #fafafa);
}
.prompt-preview :deep(.el-alert) { margin-bottom: 8px; }
.preview-meta {
  margin-bottom: 10px;
  color: var(--text-secondary, #606266);
  font-family: var(--font-mono, monospace);
  font-size: 11px;
}
.prompt-preview pre {
  max-height: 220px;
  margin: 6px 0 12px;
  padding: 10px;
  overflow: auto;
  white-space: pre-wrap;
  word-break: break-word;
  border-radius: var(--radius-sm, 4px);
  background: var(--surface, #fff);
  font-family: var(--font-mono, monospace);
  font-size: 12px;
  line-height: 1.6;
}
.legacy-config { margin: 12px 0; }
.legacy-config pre {
  margin: 0;
  overflow: auto;
  font-family: var(--font-mono, monospace);
  font-size: 12px;
}
.preview-columns {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 12px;
}
@media (max-width: 760px) {
  .form-grid--two,
  .form-grid--three,
  .form-grid--four,
  .preview-columns { grid-template-columns: 1fr; }
}
</style>
