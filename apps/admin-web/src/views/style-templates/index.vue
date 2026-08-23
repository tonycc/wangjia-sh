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
        <el-button type="primary" size="small" @click="openCreate">新建设计风格</el-button>
      </div>
    </div>

    <el-alert v-if="errorMessage" :title="errorMessage" type="warning" show-icon :closable="false" />

    <div class="content-panel">
      <el-table v-loading="loading" :data="filteredStyles" empty-text="暂无设计风格">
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
        <el-table-column label="操作" width="220" fixed="right">
          <template #default="{ row }">
            <el-button link type="primary" size="small" @click="openEditor(row)">编辑</el-button>
            <el-button link type="primary" size="small" @click="openReferenceManager(row)">风格参考图</el-button>
            <el-button v-if="!row.enabled" link type="success" size="small" @click="toggleEnable(row)">启用</el-button>
            <el-button v-else link size="small" @click="toggleEnable(row)">禁用</el-button>
          </template>
        </el-table-column>
      </el-table>
    </div>

    <el-dialog v-model="createVisible" title="新建设计风格" width="720px">
      <el-form label-width="96px">
        <el-form-item label="风格 Code" required>
          <el-input v-model.trim="createForm.code" placeholder="例如 japandi_soft（小写字母/数字/下划线）" />
          <div class="field-hint">小写字母开头，仅含小写字母、数字、下划线，2–64 位</div>
        </el-form-item>
        <el-form-item label="名称" required>
          <el-input v-model="createForm.name" placeholder="例如 日式柔和" />
        </el-form-item>
        <el-form-item label="描述">
          <el-input v-model="createForm.description" type="textarea" :rows="3" />
        </el-form-item>
        <el-form-item label="配置来源">
          <el-radio-group v-model="createForm.kitSource">
            <el-radio value="base">继承基底风格</el-radio>
            <el-radio value="custom">自定义</el-radio>
          </el-radio-group>
        </el-form-item>
        <el-form-item v-if="createForm.kitSource === 'base'" label="基底风格">
          <el-select v-model="createForm.baseTemplateId" clearable placeholder="默认以「现代简约」为基底">
            <el-option
              v-for="style in styles"
              :key="style.id"
              :label="style.name"
              :value="style.id"
            />
          </el-select>
          <div class="field-hint">继承基底风格的 StyleKit 材质/灯光配置</div>
        </el-form-item>
        <template v-else>
          <el-divider content-position="left">StyleKit 灯光装备</el-divider>
          <el-form-item label="主光类型">
            <el-select v-model="createKit.lighting.primary_type" style="width: 200px">
              <el-option v-for="t in LIGHTING_TYPES" :key="t" :label="t" :value="t" />
            </el-select>
          </el-form-item>
          <el-form-item label="色温 (K)">
            <el-input-number v-model="createKit.lighting.color_temperature_k" :min="1000" :max="10000" :step="100" />
          </el-form-item>
          <el-form-item label="主光强度">
            <el-input-number v-model="createKit.lighting.intensity" :min="0" :max="2" :step="0.1" :precision="1" />
          </el-form-item>
          <el-form-item label="灯光位置">
            <el-select v-model="createKit.lighting.placement" style="width: 200px">
              <el-option v-for="p in LIGHTING_PLACEMENTS" :key="p" :label="p" :value="p" />
            </el-select>
          </el-form-item>
          <el-divider content-position="left">StyleKit 材质标签</el-divider>
          <el-form-item label="墙面">
            <el-input v-model="createKit.material.wall" placeholder="用逗号或顿号分隔，如：哑光乳胶漆、微水泥" />
          </el-form-item>
          <el-form-item label="地面">
            <el-input v-model="createKit.material.floor" placeholder="用逗号或顿号分隔，如：橡木地板、哑光砖" />
          </el-form-item>
          <el-form-item label="顶面">
            <el-input v-model="createKit.material.ceiling" placeholder="用逗号或顿号分隔，如：白色乳胶漆" />
          </el-form-item>
        </template>
        <el-form-item label="启用状态">
          <el-switch v-model="createForm.enabled" />
        </el-form-item>
        <el-divider content-position="left">AI 提示词</el-divider>
        <el-form-item label="风格关键词">
          <el-input v-model="createForm.prompt.styleKeywords" placeholder="用逗号或顿号分隔，如：现代、简约、通透" />
        </el-form-item>
        <el-form-item label="材质关键词">
          <el-input v-model="createForm.prompt.materialKeywords" placeholder="用逗号或顿号分隔，如：微水泥、浅色木饰面" />
        </el-form-item>
        <el-form-item label="灯光">
          <el-input v-model="createForm.prompt.lighting" placeholder="如：明亮自然光" />
        </el-form-item>
        <el-form-item label="负面提示">
          <el-input v-model="createForm.prompt.negativePrompt" type="textarea" :rows="2" placeholder="希望 AI 避免的内容，如：复杂装饰、厚重深色" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="createVisible = false">取消</el-button>
        <el-button type="primary" :loading="creating" @click="createStyle">创建</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="editorVisible" title="编辑设计风格" width="720px">
      <el-form v-if="editingStyle" label-width="96px">
        <el-form-item label="风格 ID">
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
        <el-divider content-position="left">AI 提示词</el-divider>
        <el-form-item label="风格关键词">
          <el-input v-model="form.prompt.styleKeywords" placeholder="用逗号或顿号分隔，如：现代、简约、通透" />
        </el-form-item>
        <el-form-item label="材质关键词">
          <el-input v-model="form.prompt.materialKeywords" placeholder="用逗号或顿号分隔，如：微水泥、浅色木饰面" />
        </el-form-item>
        <el-form-item label="灯光">
          <el-input v-model="form.prompt.lighting" placeholder="如：明亮自然光" />
        </el-form-item>
        <el-form-item label="负面提示">
          <el-input v-model="form.prompt.negativePrompt" type="textarea" :rows="2" placeholder="希望 AI 避免的内容，如：复杂装饰、厚重深色" />
        </el-form-item>
        <el-divider content-position="left">StyleKit 灯光装备</el-divider>
        <el-form-item label="主光类型">
          <el-select v-model="editKit.lighting.primary_type" style="width: 200px">
            <el-option v-for="t in LIGHTING_TYPES" :key="t" :label="t" :value="t" />
          </el-select>
        </el-form-item>
        <el-form-item label="色温 (K)">
          <el-input-number v-model="editKit.lighting.color_temperature_k" :min="1000" :max="10000" :step="100" />
        </el-form-item>
        <el-form-item label="主光强度">
          <el-input-number v-model="editKit.lighting.intensity" :min="0" :max="2" :step="0.1" :precision="1" />
        </el-form-item>
        <el-form-item label="灯光位置">
          <el-select v-model="editKit.lighting.placement" style="width: 200px">
            <el-option v-for="p in LIGHTING_PLACEMENTS" :key="p" :label="p" :value="p" />
          </el-select>
        </el-form-item>
        <el-divider content-position="left">StyleKit 材质标签</el-divider>
        <el-form-item label="墙面">
          <el-input v-model="editKit.material.wall" placeholder="用逗号或顿号分隔，如：哑光乳胶漆、微水泥" />
        </el-form-item>
        <el-form-item label="地面">
          <el-input v-model="editKit.material.floor" placeholder="用逗号或顿号分隔，如：橡木地板、哑光砖" />
        </el-form-item>
        <el-form-item label="顶面">
          <el-input v-model="editKit.material.ceiling" placeholder="用逗号或顿号分隔，如：白色乳胶漆" />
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
      <el-table v-loading="referenceLoading" :data="referenceAssets" empty-text="暂无风格参考图">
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
              <el-tag v-if="row.is_cover" type="warning" size="small" class="cover-tag">展示图</el-tag>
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
            <el-button
              v-if="row.is_cover"
              link
              type="warning"
              :loading="coverSavingId === row.id"
              @click="clearCover(row)"
            >
              取消展示图
            </el-button>
            <el-tooltip
              v-if="!row.is_cover && row.status !== 'active'"
              content="需先将启用状态改为「启用」并保存后，才能设为展示图"
              placement="top"
            >
              <span>
                <el-button link type="primary" disabled>设为展示图</el-button>
              </span>
            </el-tooltip>
            <el-button
              v-else-if="!row.is_cover"
              link
              type="primary"
              :loading="coverSavingId === row.id"
              @click="setCover(row)"
            >
              设为展示图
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
  clearStyleReferenceCover,
  createStyleReferenceAsset,
  createStyleTemplate,
  deleteStyleReferenceAsset,
  getErrorMessage,
  listStyleReferenceAssets,
  listStyleTemplates,
  setStyleReferenceCover,
  updateStyleReferenceAsset,
  updateStyleTemplate,
  type StyleReferenceAsset,
  type StyleTemplate,
} from "../../api/client";

const STYLE_CODE_PATTERN = /^[a-z][a-z0-9_]{1,63}$/;

const styles = ref<StyleTemplate[]>([]);
const loading = ref(false);
const saving = ref(false);
const errorMessage = ref("");
const search = ref("");
const enabledFilter = ref("");
const editorVisible = ref(false);
const editingStyle = ref<StyleTemplate | null>(null);
const createVisible = ref(false);
const creating = ref(false);
const referenceVisible = ref(false);
const referenceStyle = ref<StyleTemplate | null>(null);
const referenceAssets = ref<StyleReferenceAsset[]>([]);
const referenceLoading = ref(false);
const referenceUploading = ref(false);
const referenceSavingId = ref("");
const coverSavingId = ref("");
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
interface PromptFormState {
  styleKeywords: string;
  materialKeywords: string;
  lighting: string;
  negativePrompt: string;
}

function _newPromptFormState(): PromptFormState {
  return { styleKeywords: "", materialKeywords: "", lighting: "", negativePrompt: "" };
}

const form = reactive({
  description: "", enabled: true, name: "", prompt: _newPromptFormState(),
});
const createForm = reactive({
  code: "",
  name: "",
  description: "",
  enabled: false,
  baseTemplateId: null as string | null,
  kitSource: "base" as "base" | "custom",
  prompt: _newPromptFormState(),
});

function loadPromptForm(
  target: PromptFormState,
  promptConfig: Record<string, unknown> | null | undefined,
): void {
  const pc = promptConfig ?? {};
  const toCsv = (v: unknown): string =>
    Array.isArray(v) ? v.filter((x): x is string => typeof x === "string").join("、") : "";
  target.styleKeywords = toCsv(pc.style_keywords);
  target.materialKeywords = toCsv(pc.material_keywords);
  target.lighting = typeof pc.lighting === "string" ? pc.lighting : "";
  target.negativePrompt = typeof pc.negative_prompt === "string" ? pc.negative_prompt : "";
}

function buildPromptConfig(
  source: PromptFormState,
  base?: Record<string, unknown> | null,
): Record<string, unknown> {
  // 以原配置为基底，仅更新/删除四个受管字段，保留未在表单展示的自定义字段
  const config: Record<string, unknown> = { ...(base ?? {}) };
  const managed: Array<[string, unknown]> = [
    ["style_keywords", _csvToTags(source.styleKeywords)],
    ["material_keywords", _csvToTags(source.materialKeywords)],
    ["lighting", source.lighting.trim()],
    ["negative_prompt", source.negativePrompt.trim()],
  ];
  for (const [key, value] of managed) {
    const empty = Array.isArray(value) ? value.length === 0 : value === "";
    if (empty) delete config[key];
    else config[key] = value;
  }
  return config;
}

const LIGHTING_TYPES = ["ambient", "directional", "point", "spot"] as const;
const LIGHTING_PLACEMENTS = ["ceiling_center", "wall_wash", "corner_fill"] as const;

interface KitMaterialForm {
  wall: string;
  floor: string;
  ceiling: string;
}

interface KitLightingForm {
  primary_type: string;
  color_temperature_k: number;
  intensity: number;
  placement: string;
}

interface KitFormState {
  material: KitMaterialForm;
  lighting: KitLightingForm;
}

function _newKitFormState(): KitFormState {
  return {
    material: { wall: "", floor: "", ceiling: "" },
    lighting: {
      primary_type: "ambient",
      color_temperature_k: 4000,
      intensity: 1.0,
      placement: "ceiling_center",
    },
  };
}

const editKit = reactive<KitFormState>(_newKitFormState());
const createKit = reactive<KitFormState>(_newKitFormState());

function _tagsToCsv(tags: unknown): string {
  return Array.isArray(tags)
    ? tags.filter((t): t is string => typeof t === "string").join("、")
    : "";
}

function _csvToTags(csv: string): string[] {
  return csv
    .split(/[,，、;；]/)
    .map((t) => t.trim())
    .filter(Boolean);
}

function loadKitForm(
  target: { material: KitMaterialForm; lighting: KitLightingForm },
  kit: Record<string, unknown> | null | undefined,
): void {
  const mat = (kit?.material_slots ?? {}) as Record<string, Record<string, unknown>>;
  target.material.wall = _tagsToCsv(mat.wall?.tags);
  target.material.floor = _tagsToCsv(mat.floor?.tags);
  target.material.ceiling = _tagsToCsv(mat.ceiling?.tags);
  const rig = (kit?.lighting_rig ?? {}) as Record<string, unknown>;
  target.lighting.color_temperature_k =
    typeof rig.color_temperature_k === "number" ? rig.color_temperature_k : 4000;
  target.lighting.intensity = typeof rig.intensity === "number" ? rig.intensity : 1.0;
  target.lighting.primary_type =
    typeof rig.primary_type === "string" ? rig.primary_type : "ambient";
  target.lighting.placement =
    typeof rig.placement === "string" ? rig.placement : "ceiling_center";
}

function buildStyleKitConfig(
  source: { material: KitMaterialForm; lighting: KitLightingForm },
  baseKit: Record<string, unknown> | null | undefined,
): Record<string, unknown> {
  const base = baseKit ?? {};
  const materialSlots = { ...((base.material_slots ?? {}) as Record<string, unknown>) };
  for (const slotKey of ["wall", "floor", "ceiling"] as const) {
    const slot = { ...((materialSlots[slotKey] ?? {}) as Record<string, unknown>) };
    slot.tags = _csvToTags(source.material[slotKey]);
    materialSlots[slotKey] = slot;
  }
  const lightingRig = {
    ...((base.lighting_rig ?? {}) as Record<string, unknown>),
    primary_type: source.lighting.primary_type,
    color_temperature_k: source.lighting.color_temperature_k,
    intensity: source.lighting.intensity,
    placement: source.lighting.placement,
  };
  return { ...base, material_slots: materialSlots, lighting_rig: lightingRig };
}

// 新建：基于默认 kit（继承「现代简约」）起步
function defaultCreateBaseKit(): Record<string, unknown> {
  const modern = styles.value.find((s) => s.code === "modern_minimal");
  return (modern?.style_kit_config ?? {}) as Record<string, unknown>;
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

function openCreate(): void {
  createForm.code = "";
  createForm.name = "";
  createForm.description = "";
  createForm.enabled = false;
  createForm.baseTemplateId = null;
  createForm.kitSource = "base";
  loadPromptForm(createForm.prompt, {});
  loadKitForm(createKit, defaultCreateBaseKit());
  createVisible.value = true;
}

async function createStyle(): Promise<void> {
  if (!createForm.code || !createForm.name) {
    ElMessage.error("风格 Code 和名称必填");
    return;
  }
  if (!STYLE_CODE_PATTERN.test(createForm.code)) {
    ElMessage.error("风格 Code 格式不正确：小写字母开头，仅含小写字母、数字、下划线");
    return;
  }
  creating.value = true;
  try {
    const isCustom = createForm.kitSource === "custom";
    await createStyleTemplate({
      code: createForm.code,
      name: createForm.name,
      description: createForm.description,
      enabled: createForm.enabled,
      prompt_config: buildPromptConfig(createForm.prompt),
      base_template_id: isCustom ? null : createForm.baseTemplateId,
      style_kit_config: isCustom
        ? buildStyleKitConfig(createKit, defaultCreateBaseKit())
        : null,
    });
    ElMessage.success("设计风格已创建");
    createVisible.value = false;
    await loadStyles();
  } catch (error) {
    ElMessage.error(getErrorMessage(error, "创建失败"));
  } finally {
    creating.value = false;
  }
}

function openEditor(style: StyleTemplate): void {
  editingStyle.value = style;
  form.description = style.description;
  form.enabled = style.enabled;
  form.name = style.name;
  loadPromptForm(form.prompt, style.prompt_config);
  loadKitForm(editKit, style.style_kit_config);
  editorVisible.value = true;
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

async function setCover(asset: StyleReferenceAsset): Promise<void> {
  coverSavingId.value = asset.id;
  try {
    await setStyleReferenceCover(asset.id);
    ElMessage.success("已设为小程序展示图");
    await loadReferenceAssets();
  } catch (error) {
    ElMessage.error(getErrorMessage(error, "设置展示图失败"));
  } finally {
    coverSavingId.value = "";
  }
}

async function clearCover(asset: StyleReferenceAsset): Promise<void> {
  coverSavingId.value = asset.id;
  try {
    await clearStyleReferenceCover(asset.id);
    ElMessage.success("已取消展示图");
    await loadReferenceAssets();
  } catch (error) {
    ElMessage.error(getErrorMessage(error, "取消展示图失败"));
  } finally {
    coverSavingId.value = "";
  }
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
    errorMessage.value = getErrorMessage(error, "设计风格加载失败");
  } finally { loading.value = false; }
}

async function saveStyle(): Promise<void> {
  if (!editingStyle.value) return;
  saving.value = true;
  try {
    await updateStyleTemplate(editingStyle.value.id, {
      description: form.description, enabled: form.enabled,
      name: form.name, prompt_config: buildPromptConfig(form.prompt, editingStyle.value.prompt_config),
      style_kit_config: buildStyleKitConfig(editKit, editingStyle.value.style_kit_config),
    });
    ElMessage.success("设计风格已保存");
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
.cover-tag { align-self: flex-start; }
</style>
