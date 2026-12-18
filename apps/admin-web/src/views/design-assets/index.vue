<template>
  <section class="ops-page">
    <el-alert
      v-if="errorMessage"
      :title="errorMessage"
      type="error"
      show-icon
      @close="errorMessage = ''"
    />
    <el-alert
      v-if="successMessage"
      :title="successMessage"
      type="success"
      show-icon
      @close="successMessage = ''"
    />

    <section class="content-panel filter-panel">
      <div class="status-tabs">
        <button
          v-for="tab in tabs"
          :key="tab.value"
          class="status-tab"
          :class="{ active: statusFilter === tab.value }"
          @click="statusFilter = tab.value"
        >
          {{ tab.label }} <span class="tab-count">{{ countFor(tab.value) }}</span>
        </button>
      </div>
      <div class="filter-bar">
        <el-input
          v-model="keyword"
          clearable
          placeholder="搜索名称或编码，回车查询"
          size="small"
          style="width: 260px"
          @keyup.enter="applyFilters"
          @clear="applyFilters"
        />
        <el-select
          v-model="category"
          clearable
          placeholder="物品类别"
          size="small"
          style="width: 150px"
          @change="applyFilters"
        >
          <el-option
            v-for="item in categoryOptions"
            :key="item.code"
            :label="semanticCategoryDisplayLabel(item)"
            :value="item.code"
          />
        </el-select>
        <el-select
          v-model="derivationFilter"
          clearable
          placeholder="派生状态"
          size="small"
          style="width: 150px"
        >
          <el-option
            v-for="item in derivationFilterOptions"
            :key="item.value"
            :label="item.label"
            :value="item.value"
          />
        </el-select>
        <el-select
          v-model="styleFilter"
          clearable
          placeholder="适用风格"
          size="small"
          style="width: 150px"
        >
          <el-option
            v-for="item in styleTemplates"
            :key="item.id"
            :label="item.name"
            :value="item.id"
          />
        </el-select>
        <el-button
          v-if="canWrite"
          class="create-button"
          type="primary"
          size="small"
          @click="openCreateDialog"
        >
          新建 3D 家具
        </el-button>
      </div>
    </section>

    <section class="content-panel">
      <el-table
        :data="pagedAssets"
        v-loading="loading"
        class="data-table"
        :empty-text="hasActiveFilters ? '没有找到匹配当前筛选条件的 3D 家具' : '暂无 3D 家具'"
      >
        <el-table-column label="资产">
          <template #default="{ row }">
            <el-popover
              :key="row.id"
              :visible="previewAssetId === row.id"
              placement="right-start"
              :width="720"
              trigger="click"
              popper-class="design-asset-preview-popper"
              @update:visible="(visible: boolean) => togglePreview(row, visible)"
            >
              <template #reference>
                <button
                  type="button"
                  class="asset-name asset-name-button"
                  data-action="preview"
                >
                  {{ row.name }}
                </button>
              </template>
              <div v-if="previewAssetId === row.id" class="asset-preview-popover">
                <div class="asset-preview-heading">
                  <div>
                    <strong>{{ previewAsset?.name || row.name }}</strong>
                    <span class="muted">模型预览</span>
                  </div>
                  <el-button link size="small" @click="closePreview">关闭</el-button>
                </div>
                <div v-loading="previewLoading" class="asset-preview-body">
                  <el-alert
                    v-if="previewError"
                    :title="previewError"
                    type="error"
                    :closable="false"
                    show-icon
                  />
                  <div v-if="previewModelArtifact?.preview_url" class="asset-preview-stage">
                    <DesignAssetModelViewer
                      :key="previewModelArtifact.preview_url"
                      :src="previewModelArtifact.preview_url"
                      :alt="`${previewAsset?.name || '3D 家具'} 3D 模型预览`"
                      @refresh="refreshPreview"
                    />
                    <div class="asset-preview-meta">
                      <strong>3D 模型预览</strong>
                      <span class="muted">
                        {{ previewAsset?.code }} ·
                        {{ previewModelArtifact.variant === "default" ? "标准模型" : previewModelArtifact.variant }}
                      </span>
                    </div>
                  </div>
                  <el-empty
                    v-else-if="!previewLoading && !previewError"
                    :description="previewEmptyMessage"
                    :image-size="96"
                  />
                </div>
              </div>
            </el-popover>
            <div class="muted code-text">
              {{ row.code }} · {{ categoryLabel(row.semantic_category) }}
            </div>
          </template>
        </el-table-column>
        <el-table-column label="源模型">
          <template #default="{ row }">
            <span :class="['status-tag', row.source_ready ? 'success' : 'closed']">
              {{ row.source_ready ? "已入库" : "待上传" }}
            </span>
          </template>
        </el-table-column>
        <el-table-column label="自动派生">
          <template #default="{ row }">
            <div class="stack-cell">
              <span :class="['status-tag', derivationStatusClass(row.derivation_status)]">
                {{ derivationStatusLabel(row.derivation_status) }}
              </span>
              <span v-if="derivationNote(row)" class="status-note">
                {{ derivationNote(row) }}
              </span>
            </div>
          </template>
        </el-table-column>
        <el-table-column label="交付就绪" min-width="230">
          <template #default="{ row }">
            <div class="readiness-tags">
              <span :class="['status-tag', row.catalog_ready ? 'success' : 'closed']">
                {{ row.catalog_ready ? "解析完成" : "待解析" }}
              </span>
              <span :class="['status-tag', row.mobile_ready ? 'success' : 'closed']">
                小程序{{ row.mobile_ready ? "就绪" : "待派生" }}
              </span>
              <span :class="['status-tag', row.ai_ready ? 'success' : 'closed']">
                AI{{ row.ai_ready ? "就绪" : "待派生" }}
              </span>
            </div>
          </template>
        </el-table-column>
        <el-table-column label="状态">
          <template #default="{ row }">
            <span :class="['status-tag', assetStatusClass(row.status)]">
              {{ assetStatusLabel(row.status) }}
            </span>
          </template>
        </el-table-column>
        <el-table-column label="适用空间" min-width="150">
          <template #default="{ row }">
            <div class="style-cell">
              <el-tag
                v-for="label in roomLabelsFor(row)"
                :key="label"
                size="small"
                effect="plain"
              >
                {{ label }}
              </el-tag>
              <span v-if="!roomLabelsFor(row).length" class="muted">全部空间</span>
            </div>
          </template>
        </el-table-column>
        <el-table-column label="适用风格">
          <template #default="{ row }">
            <div class="style-cell">
              <el-tag
                v-for="label in styleLabelsFor(row)"
                :key="label"
                size="small"
                effect="plain"
              >
                {{ label }}
              </el-tag>
              <span v-if="!styleLabelsFor(row).length" class="muted">通用</span>
            </div>
          </template>
        </el-table-column>
        <el-table-column label="更新时间">
          <template #default="{ row }">
            <span class="muted">{{ formatDateTime(row.updated_at) }}</span>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="260" fixed="right">
          <template #default="{ row }">
            <div class="action-buttons">
              <el-button
                v-if="canWrite"
                link
                type="primary"
                size="small"
                data-action="edit"
                @click="openEditDialog(row)"
              >
                编辑
              </el-button>
              <el-button
                link
                type="primary"
                size="small"
                @click="router.push(`/admin/design-assets/${row.id}`)"
              >
                查看详情
              </el-button>
              <el-button
                v-if="!row.source_ready && canWrite && row.status === 'draft'"
                link
                type="primary"
                size="small"
                @click="router.push(`/admin/design-assets/${row.id}`)"
              >
                上传源模型
              </el-button>
              <el-button
                v-if="canPublish && row.status === 'active'"
                link
                type="warning"
                size="small"
                @click="retireAsset(row)"
              >
                下线
              </el-button>
              <el-button
                v-if="canWrite"
                link
                type="danger"
                size="small"
                @click="removeAsset(row)"
              >
                删除
              </el-button>
            </div>
          </template>
        </el-table-column>
      </el-table>
      <div class="table-footer">
        <span class="footer-total">
          {{ hasActiveFilters
            ? `筛选结果 ${filteredAssets.length} 条 · 全部 3D 家具 ${assets.length} 条`
            : `共 ${assets.length} 条 · 按更新时间倒序` }}
        </span>
        <div class="table-footer-actions">
          <el-button
            v-if="hasActiveFilters"
            link
            type="primary"
            size="small"
            @click="resetFilters"
          >
            清空筛选条件
          </el-button>
          <el-pagination
            v-if="filteredAssets.length > 0"
            v-model:current-page="currentPage"
            v-model:page-size="pageSize"
            class="design-asset-pagination"
            :page-sizes="[10, 20, 50, 100]"
            :total="filteredAssets.length"
            background
            layout="total, sizes, prev, pager, next"
            size="small"
          />
        </div>
      </div>
    </section>

    <el-dialog
      v-model="editVisible"
      title="编辑 3D 家具"
      width="520px"
      destroy-on-close
      @closed="resetEditForm"
    >
      <el-form label-position="top">
        <el-alert
          v-if="editError"
          class="form-error"
          :title="editError"
          type="error"
          :closable="false"
          show-icon
        />
        <el-alert
          v-if="editClassificationNotice"
          class="form-notice"
          :title="editClassificationNotice"
          type="info"
          :closable="false"
          show-icon
        />
        <el-form-item label="名称" required>
          <div data-field="edit-name">
            <el-input
              v-model="editForm.name"
              placeholder="请输入新的资产名称"
              :disabled="editSaving"
            />
          </div>
        </el-form-item>
        <el-form-item label="物品类别" required>
          <el-select
            v-model="editForm.semantic_category"
            data-field="edit-semantic-category"
            filterable
            placeholder="请选择物品类别"
            style="width: 100%"
            :disabled="!editClassificationEditable || editSaving"
          >
            <el-option
              v-for="item in editCategoryOptions"
              :key="item.code"
              :label="semanticCategoryDisplayLabel(item)"
              :value="item.code"
            />
          </el-select>
          <p v-if="!editClassificationEditable" class="field-hint">
            需要调整类别时，请新建 3D 家具并重新派生。
          </p>
        </el-form-item>
        <el-form-item label="适用空间">
          <el-select
            v-model="editForm.applicable_room_type_codes"
            data-field="edit-rooms"
            multiple
            collapse-tags
            collapse-tags-tooltip
            placeholder="不选择则适用于全部空间"
            style="width: 100%"
            :disabled="!editRoomScopeEditable || editSaving"
          >
            <el-option
              v-for="item in roomTypeOptions"
              :key="item.code"
              :label="item.label"
              :value="item.code"
            />
          </el-select>
        </el-form-item>
        <el-form-item label="适用风格">
          <el-select
            v-model="editForm.style_template_ids"
            data-field="edit-styles"
            multiple
            collapse-tags
            collapse-tags-tooltip
            placeholder="不选择则作为通用资产"
            style="width: 100%"
            :disabled="editSaving"
          >
            <el-option
              v-for="template in styleTemplates"
              :key="template.id"
              :label="template.name"
              :value="template.id"
            />
          </el-select>
          <p class="field-hint">
            不选择风格则作为通用资产；修改适用风格不会重新派生模型。
          </p>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button :disabled="editSaving" @click="editVisible = false">取消</el-button>
        <el-button
          type="primary"
          :loading="editSaving"
          :disabled="!editFormValid"
          data-action="save-edit"
          @click="saveEdit"
        >
          保存
        </el-button>
      </template>
    </el-dialog>

    <el-dialog
      v-model="createVisible"
      title="新建 3D 家具"
      width="780px"
      class="design-asset-create-dialog"
      @closed="resetCreateForm"
    >
      <el-form label-position="top">
        <el-alert
          v-if="formError"
          class="form-error"
          :title="formError"
          type="error"
          :closable="false"
          show-icon
        />
        <el-alert
          v-if="formNotice"
          class="form-notice"
          :title="formNotice"
          type="info"
          :closable="false"
          show-icon
        />
        <el-form-item label="源模型（FBX/OBJ/ZIP）" required>
          <input
            id="design-asset-source-file"
            ref="sourceFileInput"
            class="file-input"
            type="file"
            accept=".fbx,.obj,.zip,model/obj,text/plain,application/zip,application/octet-stream"
            :disabled="creating"
            @change="selectSourceFile"
          />
          <div class="selected-file">{{ sourceFile?.name || "尚未选择文件" }}</div>
          <p class="field-hint">
            支持单个 Binary FBX、单个 OBJ，或仅含一个 FBX/OBJ、MTL 与本地贴图的 ZIP，
            最大 200 MiB。选择文件后将自动带入名称并派生 2D、3D 预览和 AI 控制产物。
          </p>
        </el-form-item>
        <el-form-item label="名称" required>
          <el-input v-model="form.name" placeholder="请输入资产名称" />
        </el-form-item>
        <el-form-item label="物品类别" required>
          <div class="category-picker" data-field="semantic-category">
            <div class="category-picker-toolbar">
              <div class="category-group-pills" role="tablist" aria-label="按空间筛选类别">
                <button
                  v-for="group in categoryGroupTabs"
                  :key="group"
                  type="button"
                  role="tab"
                  class="category-group-pill"
                  :class="{ active: activeCategoryGroup === group }"
                  :aria-selected="activeCategoryGroup === group"
                  :data-category-group="group"
                  @click="activeCategoryGroup = group"
                >
                  {{ group }}
                </button>
              </div>
              <el-input
                v-model="categorySearchKeyword"
                size="small"
                clearable
                placeholder="搜索类别"
                class="category-search-input"
              />
            </div>
            <div class="category-chip-list">
              <button
                v-for="item in visibleEnabledCategories"
                :key="item.code"
                type="button"
                class="category-chip"
                :class="{ active: form.semantic_category === item.code }"
                :data-category-code="item.code"
                @click="form.semantic_category = item.code"
              >
                {{ semanticCategoryDisplayLabel(item) }}
              </button>
              <span v-if="!visibleEnabledCategories.length" class="category-chip-empty">
                无匹配类别
              </span>
            </div>
          </div>
        </el-form-item>
        <div class="create-form-row">
          <el-form-item label="适用空间">
            <el-select
              v-model="form.applicable_room_type_codes"
              multiple
              collapse-tags
              collapse-tags-tooltip
              placeholder="不选择则适用于全部空间"
              style="width: 100%"
            >
              <el-option
                v-for="item in roomTypeOptions"
                :key="item.code"
                :label="item.label"
                :value="item.code"
              />
            </el-select>
          </el-form-item>
          <el-form-item v-if="styleTemplates.length" label="适用风格">
            <el-select
              v-model="createStyleTemplateIds"
              data-field="create-style-templates"
              multiple
              collapse-tags
              collapse-tags-tooltip
              placeholder="不选则默认通用"
              style="width: 100%"
            >
              <el-option
                v-for="tpl in styleTemplates"
                :key="tpl.id"
                :label="tpl.name"
                :value="tpl.id"
              />
            </el-select>
          </el-form-item>
        </div>
        <p class="derived-field-hint">
          资产编码由系统自动生成；长、宽、高将在源模型转换后自动识别，无需手工填写。
        </p>
      </el-form>
      <template #footer>
        <div class="create-dialog-footer">
          <el-checkbox v-model="stayAfterCreate" :disabled="creating" data-field="stay-after-create">
            上传后继续添加
          </el-checkbox>
          <div class="create-dialog-actions">
            <el-button :disabled="creating" @click="createVisible = false">取消</el-button>
            <el-button
              v-if="canWrite"
              type="primary"
              :loading="creating || sourceFileChecking"
              :disabled="sourceFileChecking || preflightFailed || !categoryCatalogReady"
              @click="createAsset"
            >
              {{ sourceFileChecking ? "检查文件" : uploadStage || "创建并上传" }}
            </el-button>
          </div>
        </div>
      </template>
    </el-dialog>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref, watch } from "vue";
import { ElMessageBox } from "element-plus";
import { useRouter } from "vue-router";
import DesignAssetModelViewer from "../../components/design-assets/DesignAssetModelViewer.vue";
import {
  completeDesignAssetSourceUpload,
  createDesignAsset,
  createDesignAssetSourceUploadIntent,
  deleteDesignAsset,
  getErrorMessage,
  getDesignAsset,
  getDesignAssetSemanticCategories,
  listDesignAssets,
  listStyleTemplateOptions,
  retireDesignAsset,
  updateDesignAsset,
  uploadDesignAssetSourceFile,
  type CreateDesignAssetRequest,
  type DesignAsset,
  type DesignAssetArtifact,
  type DesignAssetRoomType,
  type DesignAssetSemanticCategory,
  type UpdateDesignAssetRequest,
  type StyleTemplateOption,
} from "../../api/client";
import { useIdentityStore } from "../../stores/identity";
import { preflightDesignAssetSourceFile } from "./source-file-preflight";
import {
  semanticCategoryDisplayLabel,
} from "./semantic-category-labels";
import {
  assetStatusClass,
  assetStatusLabel,
  createSourceUploadIdempotencyKey,
  derivationProgress,
  derivationStatusClass,
  derivationStatusLabel,
  formatDateTime,
  sourceMimeType,
} from "./labels";

const router = useRouter();
const identity = useIdentityStore();
const assets = ref<DesignAsset[]>([]);
const semanticCategories = ref<DesignAssetSemanticCategory[]>([]);
const roomTypes = ref<DesignAssetRoomType[]>([]);
const categoryCatalogReady = ref(false);
const styleTemplates = ref<StyleTemplateOption[]>([]);
const loading = ref(false);
const creating = ref(false);
const editSaving = ref(false);
const sourceFileChecking = ref(false);
const errorMessage = ref("");
const successMessage = ref("");
const formError = ref("");
const formNotice = ref("");
const editError = ref("");
const uploadStage = ref("");
const activeCategoryGroup = ref("全部");
const categorySearchKeyword = ref("");
const createStyleTemplateIds = ref<string[]>([]);
const stayAfterCreate = ref(false);
const sourceFileInput = ref<HTMLInputElement | null>(null);
const preflightPassedFile = ref<File | null>(null);
const preflightFailed = ref(false);
const keyword = ref("");
const category = ref("");
const derivationFilter = ref("");
const statusFilter = ref("");
const styleFilter = ref("");
const currentPage = ref(1);
const pageSize = ref(20);
const createVisible = ref(false);
const editVisible = ref(false);
const editingAsset = ref<DesignAsset | null>(null);
const previewAssetId = ref("");
const previewAsset = ref<DesignAsset | null>(null);
const previewLoading = ref(false);
const previewError = ref("");
const sourceFile = ref<File | null>(null);
let sourceFileCheckSequence = 0;
let previewRequestSequence = 0;
const tabs = [
  { value: "", label: "全部" },
  { value: "draft", label: "草稿" },
  { value: "active", label: "已发布" },
  { value: "retired", label: "已下线" },
  { value: "blocked", label: "已阻断" },
];
const derivationFilterOptions = [
  { value: "not_started", label: "未开始" },
  { value: "in_progress", label: "进行中" },
  { value: "failed", label: "失败" },
  { value: "completed", label: "已完成" },
];
const inProgressStatuses = [
  "queued",
  "inspecting",
  "normalizing",
  "deriving",
  "validating",
  "processing",
];
const completedStatuses = ["awaiting_review", "succeeded", "completed"];
const form = ref<CreateDesignAssetRequest>({
  name: "",
  semantic_category: "",
  applicable_room_type_codes: [],
});
const editForm = ref({
  name: "",
  semantic_category: "",
  applicable_room_type_codes: [] as string[],
  style_template_ids: [] as string[],
});

const canWrite = computed(() => identity.hasPermission("design_asset:write"));
const canPublish = computed(() => identity.hasPermission("design_asset:publish"));
// 新建/编辑表单仅展示启用类别，避免选择停用类别后后端 422
const enabledCategories = computed(() =>
  semanticCategories.value.filter((item) => item.enabled),
);
const roomTypeOptions = computed(() => roomTypes.value);
const groupedEnabledCategories = computed(() => {
  const groups = new Map<string, DesignAssetSemanticCategory[]>();
  for (const item of enabledCategories.value) {
    const contexts = item.recommended_contexts ?? [];
    const roomLabels = contexts.length
      ? [...new Set(contexts.map((ctx) => ctx.room_type_label || ctx.room_type_code).filter(Boolean))]
      : ["通用 / 其他"];
    for (const roomLabel of roomLabels) {
      const list = groups.get(roomLabel) ?? [];
      list.push(item);
      groups.set(roomLabel, list);
    }
  }
  return [...groups.entries()].map(([label, items]) => ({ label, items }));
});
const categoryGroupTabs = computed(() => [
  "全部",
  ...groupedEnabledCategories.value.map((group) => group.label),
]);
const visibleEnabledCategories = computed(() => {
  const base = activeCategoryGroup.value === "全部"
    ? enabledCategories.value
    : (groupedEnabledCategories.value.find((group) => group.label === activeCategoryGroup.value)?.items ?? []);
  const needle = categorySearchKeyword.value.trim().toLowerCase();
  if (!needle) return base;
  return base.filter((item) => {
    const display = semanticCategoryDisplayLabel(item).toLowerCase();
    const aliases = (item.aliases ?? []).join(" ").toLowerCase();
    return (
      display.includes(needle)
      || item.code.toLowerCase().includes(needle)
      || aliases.includes(needle)
    );
  });
});
const categoryOptions = computed(() => {
  const options = new Map(
    semanticCategories.value
      .filter((item) => item.enabled)
      .map((item) => [item.code, item]),
  );
  for (const asset of assets.value) {
    if (!options.has(asset.semantic_category)) {
      options.set(asset.semantic_category, {
        code: asset.semantic_category,
        label: asset.semantic_category,
        layout_category: null,
        aliases: [],
        enabled: true,
        custom: false,
      });
    }
  }
  return [...options.values()];
});
const editClassificationEditable = computed(
  () => Boolean(editingAsset.value?.classification_editable),
);
const editRoomScopeEditable = computed(
  () => Boolean(editingAsset.value?.room_scope_editable),
);
const editClassificationNotice = computed(() => {
  const asset = editingAsset.value;
  if (!asset || asset.classification_editable) return "";
  if (asset.room_scope_editable) {
    return "源模型已入库并开始派生，物品类别已锁定；适用空间、名称和适用风格仍可修改。";
  }
  return "物品类别和适用空间已锁定；当前仍可修改名称和适用风格。";
});
const previewModelArtifact = computed<DesignAssetArtifact | null>(() => {
  const purposeOrder: Record<string, number> = {
    preview_lod1: 0,
    preview_lod2: 1,
  };
  return (previewAsset.value?.version?.artifacts ?? [])
    .filter((item) =>
      item.preview_url
      && item.format.toLowerCase() === "glb"
      && ["preview_lod1", "preview_lod2"].includes(item.purpose),
    )
    .sort((left, right) =>
      (purposeOrder[left.purpose] ?? 99) - (purposeOrder[right.purpose] ?? 99),
    )[0] || null;
});
const previewEmptyMessage = computed(() => {
  const asset = previewAsset.value;
  if (!asset) return "正在加载模型预览";
  if (asset.derivation_status === "failed") return "自动派生失败，暂无可用模型预览";
  if (inProgressStatuses.includes(asset.derivation_status)) {
    return "模型正在转换，完成后可在详情页查看预览";
  }
  return "当前资产暂无可用的 3D 模型预览";
});
const editCategoryOptions = computed(() => {
  const options = [...categoryOptions.value];
  const currentCode = editingAsset.value?.semantic_category;
  if (currentCode && !options.some((item) => item.code === currentCode)) {
    options.push({
      code: currentCode,
      label: currentCode,
      layout_category: null,
      aliases: [],
      enabled: false,
      custom: false,
    });
  }
  return options;
});
const editFormValid = computed(
  () => Boolean(editForm.value.name.trim())
    && (!editClassificationEditable.value || Boolean(editForm.value.semantic_category)),
);
const filteredAssets = computed(() => {
  const search = keyword.value.trim().toLowerCase();
  return assets.value
    .filter((item) => (
      (!search || item.name.toLowerCase().includes(search) || item.code.toLowerCase().includes(search))
      && (!category.value || item.semantic_category === category.value)
      && (!statusFilter.value || item.status === statusFilter.value)
      && (!styleFilter.value || matchesStyle(item))
      && matchesDerivationFilter(item)
    ))
    .slice()
    .sort((left, right) => right.updated_at.localeCompare(left.updated_at));
});
const pagedAssets = computed(() => {
  const start = (currentPage.value - 1) * pageSize.value;
  return filteredAssets.value.slice(start, start + pageSize.value);
});
const hasActiveFilters = computed(
  () => Boolean(
    keyword.value.trim() || category.value || derivationFilter.value
      || statusFilter.value || styleFilter.value,
  ),
);

function matchesStyle(item: DesignAsset) {
  if (!styleFilter.value) return true;
  const bound = item.style_template_ids ?? [];
  // 命中绑定该风格，或通用（未绑定）资产可兜底。
  return bound.length === 0 || bound.includes(styleFilter.value);
}

const styleTemplateMap = computed(
  () => new Map(styleTemplates.value.map((t) => [t.id, t.name])),
);
const roomTypeMap = computed(
  () => new Map(roomTypes.value.map((item) => [item.code, item.label])),
);
function roomLabelsFor(item: DesignAsset): string[] {
  return (item.applicable_room_type_codes ?? []).map(
    (code) => roomTypeMap.value.get(code) ?? code,
  );
}
function styleLabelsFor(item: DesignAsset): string[] {
  return (item.style_template_ids ?? []).map(
    (id) => styleTemplateMap.value.get(id) ?? id,
  );
}

function matchesDerivationFilter(item: DesignAsset) {
  if (!derivationFilter.value) return true;
  if (derivationFilter.value === "in_progress") {
    return inProgressStatuses.includes(item.derivation_status);
  }
  if (derivationFilter.value === "completed") {
    return completedStatuses.includes(item.derivation_status);
  }
  return item.derivation_status === derivationFilter.value;
}

function derivationNote(asset: DesignAsset) {
  if (asset.derivation_status === "failed") {
    return asset.activation_issue?.message || "派生失败，可在详情页重新派生";
  }
  const progress = derivationProgress(asset.derivation_status);
  if (!progress) return "";
  if (progress.index < 0) return "等待转换 Worker";
  return `阶段 ${progress.index + 1}/${progress.total} · ${progress.label}`;
}

function applyFilters() {
  // 关键词回车或清空时触发；筛选逻辑为前端实时计算，此钩子为后续服务端筛选预留。
}

function resetFilters() {
  keyword.value = "";
  category.value = "";
  derivationFilter.value = "";
  statusFilter.value = "";
  styleFilter.value = "";
}

watch(
  [keyword, category, derivationFilter, statusFilter, styleFilter, pageSize],
  () => {
    currentPage.value = 1;
  },
);

watch(
  () => filteredAssets.value.length,
  (total) => {
    const maxPage = Math.max(1, Math.ceil(total / pageSize.value));
    if (currentPage.value > maxPage) currentPage.value = maxPage;
  },
);

watch(pagedAssets, () => {
  resetPreview();
});

function openCreateDialog() {
  createVisible.value = true;
}

function openPreview(asset: DesignAsset) {
  previewAsset.value = asset;
  previewAssetId.value = asset.id;
  previewError.value = "";
  const sequence = ++previewRequestSequence;
  void loadPreview(asset.id, sequence);
}

function togglePreview(asset: DesignAsset, visible: boolean) {
  if (visible) {
    if (previewAssetId.value !== asset.id) openPreview(asset);
    return;
  }
  if (previewAssetId.value === asset.id) resetPreview();
}

async function loadPreview(assetId: string, sequence: number) {
  previewLoading.value = true;
  previewError.value = "";
  try {
    const loadedAsset = await getDesignAsset(assetId);
    if (sequence !== previewRequestSequence) return;
    previewAsset.value = loadedAsset;
  } catch (error) {
    if (sequence !== previewRequestSequence) return;
    previewError.value = getErrorMessage(error, "模型预览加载失败，请重试");
  } finally {
    if (sequence === previewRequestSequence) previewLoading.value = false;
  }
}

function refreshPreview() {
  const assetId = previewAsset.value?.id;
  if (!assetId) return;
  const sequence = ++previewRequestSequence;
  void loadPreview(assetId, sequence);
}

function resetPreview() {
  previewRequestSequence += 1;
  previewAssetId.value = "";
  previewAsset.value = null;
  previewLoading.value = false;
  previewError.value = "";
}

function closePreview() {
  resetPreview();
}

function openEditDialog(asset: DesignAsset) {
  if (!canWrite.value) return;
  editingAsset.value = asset;
  editForm.value = {
    name: asset.name,
    semantic_category: asset.semantic_category,
    applicable_room_type_codes: [...(asset.applicable_room_type_codes ?? [])],
    style_template_ids: [...(asset.style_template_ids ?? [])],
  };
  editError.value = "";
  successMessage.value = "";
  editVisible.value = true;
}

function resetEditForm() {
  editingAsset.value = null;
  editForm.value = {
    name: "",
    semantic_category: "",
    applicable_room_type_codes: [],
    style_template_ids: [],
  };
  editError.value = "";
  editSaving.value = false;
}

async function saveEdit() {
  const asset = editingAsset.value;
  if (!asset) return;
  if (!editFormValid.value) {
    editError.value = editForm.value.name.trim() ? "请选择物品类别" : "请填写资产名称";
    return;
  }
  const body: UpdateDesignAssetRequest = {};
  const nextName = editForm.value.name.trim();
  if (nextName !== asset.name) {
    body.name = nextName;
  }
  if (
    editClassificationEditable.value
    && editForm.value.semantic_category !== asset.semantic_category
  ) {
    body.semantic_category = editForm.value.semantic_category;
  }
  const nextRoomCodes = editForm.value.applicable_room_type_codes;
  const currentRoomCodes = asset.applicable_room_type_codes ?? [];
  const roomScopeChanged = nextRoomCodes.length !== currentRoomCodes.length
    || nextRoomCodes.some((code) => !currentRoomCodes.includes(code));
  if (editRoomScopeEditable.value && roomScopeChanged) {
    body.applicable_room_type_codes = [...nextRoomCodes];
  }
  const nextStyleIds = editForm.value.style_template_ids;
  const currentStyleIds = asset.style_template_ids ?? [];
  const stylesChanged = nextStyleIds.length !== currentStyleIds.length
    || nextStyleIds.some((id, index) => id !== currentStyleIds[index]);
  if (stylesChanged) {
    body.style_template_ids = [...nextStyleIds];
  }
  if (Object.keys(body).length === 0) {
    editVisible.value = false;
    return;
  }
  editSaving.value = true;
  editError.value = "";
  try {
    const updatedAsset = await updateDesignAsset(asset.id, body);
    assets.value = assets.value.map((item) => item.id === updatedAsset.id ? updatedAsset : item);
    editVisible.value = false;
    successMessage.value = `3D 家具「${updatedAsset.name}」已保存。`;
  } catch (error) {
    editError.value = getErrorMessage(error, "3D 家具保存失败，请检查可编辑项后重试");
  } finally {
    editSaving.value = false;
  }
}

function countFor(status: string) {
  return status ? assets.value.filter((item) => item.status === status).length : assets.value.length;
}

function categoryLabel(code: string) {
  const item = categoryOptions.value.find((entry) => entry.code === code);
  return item ? semanticCategoryDisplayLabel(item) : code;
}

async function selectSourceFile(event: Event) {
  const file = (event.target as HTMLInputElement).files?.[0] || null;
  const sequence = ++sourceFileCheckSequence;
  sourceFile.value = file;
  preflightPassedFile.value = null;
  preflightFailed.value = false;
  formError.value = "";
  formNotice.value = "";
  if (!file) return;

  // 名称为空时自动去掉模型扩展名回填，减少手工输入
  if (!form.value.name.trim()) {
    const inferred = file.name.replace(/\.(fbx|obj|zip)$/i, "").trim();
    if (inferred) {
      form.value.name = inferred;
    }
  }

  sourceFileChecking.value = true;
  try {
    const result = await preflightDesignAssetSourceFile(file);
    if (sequence !== sourceFileCheckSequence) return;
    preflightPassedFile.value = file;
    preflightFailed.value = false;
    if (result.ignoredArchiveMetadataCount > 0) {
      formNotice.value = `文件预检通过；已识别并会忽略 ${result.ignoredArchiveMetadataCount} 个 macOS 隐藏文件。`;
    }
  } catch (error) {
    if (sequence !== sourceFileCheckSequence) return;
    preflightPassedFile.value = null;
    preflightFailed.value = true;
    formError.value = getErrorMessage(error, "源模型文件预检失败，请重新选择文件");
  } finally {
    if (sequence === sourceFileCheckSequence) sourceFileChecking.value = false;
  }
}

function resetCreateForm() {
  sourceFileCheckSequence += 1;
  form.value = {
    name: "",
    semantic_category: "",
    applicable_room_type_codes: [],
  };
  activeCategoryGroup.value = "全部";
  categorySearchKeyword.value = "";
  createStyleTemplateIds.value = [];
  sourceFile.value = null;
  if (sourceFileInput.value) {
    sourceFileInput.value.value = "";
  }
  preflightPassedFile.value = null;
  preflightFailed.value = false;
  sourceFileChecking.value = false;
  formError.value = "";
  formNotice.value = "";
  uploadStage.value = "";
}

watch(
  () => form.value.semantic_category,
  (categoryCode) => {
    const selected = enabledCategories.value.find((item) => item.code === categoryCode);
    form.value.applicable_room_type_codes = [
      ...new Set((selected?.recommended_contexts ?? []).map((item) => item.room_type_code)),
    ];
  },
);

function validateCreateForm(): File | null {
  if (!canWrite.value) {
    formError.value = "没有创建 3D 家具的权限";
    return null;
  }
  if (!categoryCatalogReady.value) {
    formError.value = "物品类别目录尚未加载成功，请刷新页面后重试";
    return null;
  }
  if (!enabledCategories.value.some((item) => item.code === form.value.semantic_category)) {
    formError.value = "请选择当前目录中可用的物品类别";
    return null;
  }
  if (!form.value.name.trim() || !form.value.semantic_category) {
    formError.value = "请填写名称并选择物品类别";
    return null;
  }
  const file = sourceFile.value;
  if (!file) {
    formError.value = "请选择一个 FBX、OBJ 或 ZIP 源模型";
    return null;
  }
  formError.value = "";
  return file;
}

async function load() {
  loading.value = true;
  categoryCatalogReady.value = false;
  try {
    const [assetRows, categoryCatalog, styles] = await Promise.all([
      listDesignAssets(),
      getDesignAssetSemanticCategories(),
      listStyleTemplateOptions().catch(() => [] as StyleTemplateOption[]),
    ]);
    assets.value = assetRows;
    currentPage.value = 1;
    semanticCategories.value = categoryCatalog.categories;
    roomTypes.value = categoryCatalog.room_types ?? [];
    categoryCatalogReady.value = true;
    styleTemplates.value = styles;
    errorMessage.value = "";
  } catch (error) {
    errorMessage.value = getErrorMessage(error, "3D 家具加载失败");
    semanticCategories.value = [];
    roomTypes.value = [];
  } finally {
    loading.value = false;
  }
}

async function retireAsset(asset: DesignAsset) {
  let reason: string;
  try {
    const result = await ElMessageBox.prompt(
      `确定下线 3D 家具「${asset.name}」吗？下线后将从可用列表移除，删除前必须先下线。`,
      "资产下线",
      {
        confirmButtonText: "确认下线",
        cancelButtonText: "取消",
        type: "warning",
        inputPlaceholder: "请填写下线原因",
        inputValidator: (value: string) =>
          value && value.trim() ? true : "必须填写下线原因",
      },
    );
    reason = result.value.trim();
  } catch {
    return;
  }
  loading.value = true;
  try {
    await retireDesignAsset(asset.id, reason);
    await load();
  } catch (error) {
    errorMessage.value = getErrorMessage(error, "下线失败");
  } finally {
    loading.value = false;
  }
}

async function removeAsset(asset: DesignAsset) {
  try {
    await ElMessageBox.confirm(
      `确定删除 3D 家具「${asset.name}」吗？删除后将从列表隐藏，已发布家具需要先下线。`,
      "删除 3D 家具",
      { confirmButtonText: "确认删除", cancelButtonText: "取消", type: "warning" },
    );
  } catch {
    return;
  }
  loading.value = true;
  try {
    await deleteDesignAsset(asset.id);
    assets.value = assets.value.filter((item) => item.id !== asset.id);
  } catch (error) {
    errorMessage.value = getErrorMessage(error, "删除失败");
  } finally {
    loading.value = false;
  }
}

async function createAsset() {
  const file = validateCreateForm();
  if (!file) return;
  creating.value = true;
  let createdAsset: DesignAsset | null = null;
  try {
    if (preflightPassedFile.value !== file) {
      uploadStage.value = "检查文件";
      const preflightResult = await preflightDesignAssetSourceFile(file);
      if (!validateCreateForm()) return;
      preflightPassedFile.value = file;
      preflightFailed.value = false;
      formNotice.value = preflightResult.ignoredArchiveMetadataCount > 0
        ? `文件预检通过；已识别并会忽略 ${preflightResult.ignoredArchiveMetadataCount} 个 macOS 隐藏文件。`
        : "";
    }
    uploadStage.value = "创建草稿";
    createdAsset = await createDesignAsset({
      name: form.value.name.trim(),
      semantic_category: form.value.semantic_category,
      applicable_room_type_codes: form.value.applicable_room_type_codes,
    });
    if (!createdAsset.version) throw new Error("资产版本创建失败");

    uploadStage.value = "申请直传";
    const intent = await createDesignAssetSourceUploadIntent(
      createdAsset.id,
      createdAsset.version.id,
      {
        file_name: file.name,
        mime_type: sourceMimeType(file),
        byte_size: file.size,
        idempotency_key: createSourceUploadIdempotencyKey(),
      },
    );
    uploadStage.value = "上传源模型";
    await uploadDesignAssetSourceFile(intent, file);
    uploadStage.value = "校验并入库";
    let completedAsset = await completeDesignAssetSourceUpload(
      createdAsset.id,
      createdAsset.version.id,
      intent.id,
    );
    if (createStyleTemplateIds.value.length > 0) {
      completedAsset = await updateDesignAsset(completedAsset.id, {
        style_template_ids: [...createStyleTemplateIds.value],
      });
    }
    assets.value = [completedAsset, ...assets.value.filter((item) => item.id !== completedAsset.id)];
    currentPage.value = 1;
    if (stayAfterCreate.value) {
      const uploadedName = completedAsset.name;
      resetCreateForm();
      formNotice.value = `「${uploadedName}」已上传并开始自动派生，可继续添加下一个。`;
    } else {
      createVisible.value = false;
      await router.push(`/admin/design-assets/${completedAsset.id}`);
    }
  } catch (error) {
    if (createdAsset) {
      // 上传或入库失败时自动清理空草稿，避免列表残留脏记录
      try {
        await deleteDesignAsset(createdAsset.id);
      } catch {
        // 清理失败不覆盖原始上传错误提示
      }
    }
    formError.value = getErrorMessage(error, "3D 家具创建失败，请检查文件后重试");
  } finally {
    creating.value = false;
    uploadStage.value = "";
  }
}

onMounted(load);
</script>

<style scoped>
.asset-name {
  color: var(--color-primary);
  font-weight: var(--font-weight-title);
  text-decoration: none;
}

.asset-name-button {
  display: inline-block;
  padding: 0;
  font: inherit;
  text-align: left;
  background: transparent;
  border: 0;
  cursor: pointer;
}

.asset-name-button:hover {
  text-decoration: underline;
}

:deep(.el-table__cell) {
  vertical-align: middle;
}

.create-button {
  margin-left: auto;
}

.readiness-tags,
.action-buttons {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
}

.style-cell {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 4px;
}

.readiness-tags {
  flex-wrap: nowrap;
}

.nowrap {
  white-space: nowrap;
}

.stack-cell {
  display: grid;
  gap: 4px;
  justify-items: start;
}

.status-note {
  color: var(--color-text-muted);
  font-size: var(--font-size-caption);
}

.table-footer {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--spacing-card);
}

.table-footer-actions {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: var(--spacing-card);
  min-width: 0;
}

.form-error,
.form-notice {
  margin-bottom: var(--spacing-card);
}

.asset-preview-popover {
  display: grid;
  gap: var(--spacing-card);
  width: 100%;
}

.asset-preview-heading {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--spacing-card);
}

.asset-preview-heading > div {
  display: grid;
  gap: 4px;
}

.asset-preview-body {
  display: grid;
  gap: var(--spacing-card);
  min-height: 180px;
}

.asset-preview-stage {
  display: grid;
  gap: var(--spacing-card);
}

.asset-preview-meta {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--spacing-card);
}

.file-input {
  width: 100%;
  color: var(--color-text-primary);
  font-size: var(--font-size-body);
}

.selected-file {
  overflow: hidden;
  width: 100%;
  margin-top: 8px;
  color: var(--color-text-secondary);
  font-size: var(--font-size-caption);
  text-overflow: ellipsis;
  white-space: nowrap;
}

.field-hint {
  margin: 6px 0 0;
  color: var(--color-text-muted);
  font-size: var(--font-size-caption);
  line-height: 1.5;
}

.derived-field-hint {
  margin: 0 0 var(--spacing-card);
  color: var(--color-text-secondary);
  font-size: var(--font-size-caption);
  line-height: 1.5;
}

.create-dialog-footer {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  width: 100%;
}

.create-dialog-actions {
  display: flex;
  align-items: center;
  gap: 8px;
}

.design-asset-create-dialog {
  max-width: calc(100vw - 32px);
}

.design-asset-create-dialog :deep(.el-dialog__body) {
  padding-top: 4px;
  padding-bottom: 8px;
}

.create-form-row {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(240px, 1fr));
  gap: 12px;
}

.category-picker {
  display: flex;
  flex-direction: column;
  gap: 8px;
  width: 100%;
}

.category-picker-toolbar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.category-group-pills {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 4px;
  flex: 1;
  min-width: 0;
}

.category-group-pill {
  padding: 3px 10px;
  border: 1px solid var(--color-border);
  border-radius: 999px;
  background: var(--color-bg-base);
  color: var(--color-text-secondary);
  font-size: var(--font-size-caption);
  line-height: 1.4;
  cursor: pointer;
  transition: background-color 0.15s ease, border-color 0.15s ease, color 0.15s ease;
}

.category-group-pill:hover {
  border-color: var(--color-primary);
  color: var(--color-primary);
}

.category-group-pill.active {
  border-color: var(--color-primary);
  background: var(--color-primary-subtle);
  color: var(--color-primary);
  font-weight: 500;
}

.category-search-input {
  width: 140px;
  flex-shrink: 0;
}

.category-chip-list {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  max-height: 200px;
  overflow-y: auto;
  padding: 10px;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-control);
  background: var(--color-bg-subtle);
}

.category-chip {
  padding: 4px 10px;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-control);
  background: var(--color-bg-base);
  color: var(--color-text-primary);
  font-size: var(--font-size-caption);
  line-height: 1.4;
  cursor: pointer;
  transition: background-color 0.15s ease, border-color 0.15s ease, color 0.15s ease;
}

.category-chip:hover {
  border-color: var(--color-primary);
  color: var(--color-primary);
}

.category-chip.active {
  border-color: var(--color-primary);
  background: var(--color-primary);
  color: #ffffff;
  font-weight: 500;
}

.category-chip-empty {
  color: var(--color-text-muted);
  font-size: var(--font-size-caption);
}
</style>
