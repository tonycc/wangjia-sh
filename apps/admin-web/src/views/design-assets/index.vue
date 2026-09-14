<template>
  <section class="ops-page">
    <el-alert
      v-if="errorMessage"
      :title="errorMessage"
      type="error"
      show-icon
      @close="errorMessage = ''"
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
          新建设计资产
        </el-button>
      </div>
    </section>

    <section class="content-panel">
      <el-table
        :data="pagedAssets"
        v-loading="loading"
        class="data-table"
        :empty-text="hasActiveFilters ? '没有找到匹配当前筛选条件的设计资产' : '暂无设计资产'"
      >
        <el-table-column label="资产">
          <template #default="{ row }">
            <router-link class="asset-name" :to="`/admin/design-assets/${row.id}`">
              {{ row.name }}
            </router-link>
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
        <el-table-column label="操作" width="170" fixed="right">
          <template #default="{ row }">
            <div class="action-buttons">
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
            ? `筛选结果 ${filteredAssets.length} 条 · 全部资产 ${assets.length} 条`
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
      v-model="createVisible"
      title="新建设计资产"
      width="620px"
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
        <el-form-item label="名称" required>
          <el-input v-model="form.name" placeholder="请输入资产名称" />
        </el-form-item>
        <el-form-item label="物品类别" required>
          <div class="category-lookup">
            <el-input
              v-model="categoryLookupKeyword"
              clearable
              placeholder="搜索名称、编码或别名"
              size="small"
            />
            <el-select v-model="roomLookup" clearable placeholder="全部空间" size="small">
              <el-option
                v-for="item in recommendedRoomOptions"
                :key="item.code"
                :label="item.label"
                :value="item.code"
              />
            </el-select>
            <el-select v-model="zoneLookup" clearable placeholder="全部功能区" size="small">
              <el-option
                v-for="item in recommendedZoneOptions"
                :key="item.code"
                :label="item.label"
                :value="item.code"
              />
            </el-select>
            <el-button link type="primary" size="small" @click="viewAllCategories">
              查看全部
            </el-button>
          </div>
          <div v-if="selectedCategoryOutsideLookup" class="field-hint lookup-warning">
            已选类别不符合当前查找条件，仍保留选择；清除条件或点击“查看全部”可恢复。
          </div>
          <el-alert
            v-if="!filteredEnabledCategories.length"
            class="lookup-empty"
            title="当前查找没有结果，可点击“查看全部”恢复完整目录"
            type="info"
            :closable="false"
          />
          <el-select
            v-model="form.semantic_category"
            data-field="semantic-category"
            filterable
            placeholder="请选择物品类别"
            style="width: 100%"
          >
            <el-option
              v-for="item in filteredEnabledCategories"
              :key="item.code"
              :label="semanticCategoryDisplayLabel(item)"
              :value="item.code"
            />
          </el-select>
        </el-form-item>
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
          <p class="field-hint">
            已按物品类别带入推荐空间，可继续调整；源模型入库并开始派生后将锁定。
          </p>
        </el-form-item>
        <p class="derived-field-hint">
          资产编码由系统自动生成；长、宽、高将在源模型转换后自动识别，无需手工填写。
        </p>
        <el-form-item label="源模型（FBX/OBJ/ZIP）" required>
          <input
            id="design-asset-source-file"
            class="file-input"
            type="file"
            accept=".fbx,.obj,.zip,model/obj,text/plain,application/zip,application/octet-stream"
            :disabled="creating"
            @change="selectSourceFile"
          />
          <div class="selected-file">{{ sourceFile?.name || "尚未选择文件" }}</div>
          <p class="field-hint">
            支持单个 Binary FBX、单个 OBJ，或仅含一个 FBX/OBJ、MTL 与本地贴图的 ZIP，
            最大 200 MiB。OBJ 如需保留完整材质请使用 ZIP，并按 1 单位 = 1 米、Y-up、-Z 前方
            导出。系统会自动派生 2D、小程序预览和 AI 控制产物，无需分别上传。
          </p>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button :disabled="creating" @click="createVisible = false">取消</el-button>
        <el-button
          v-if="canWrite"
          type="primary"
          :loading="creating || sourceFileChecking"
          :disabled="sourceFileChecking || !categoryCatalogReady"
          @click="createAsset"
        >
          {{ sourceFileChecking ? "检查文件" : uploadStage || "创建并上传" }}
        </el-button>
      </template>
    </el-dialog>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref, watch } from "vue";
import { ElMessageBox } from "element-plus";
import { useRouter } from "vue-router";
import {
  completeDesignAssetSourceUpload,
  createDesignAsset,
  createDesignAssetSourceUploadIntent,
  deleteDesignAsset,
  getErrorMessage,
  getDesignAssetSemanticCategories,
  listDesignAssets,
  listStyleTemplateOptions,
  retireDesignAsset,
  uploadDesignAssetSourceFile,
  type CreateDesignAssetRequest,
  type DesignAsset,
  type DesignAssetRoomType,
  type DesignAssetSemanticCategory,
  type StyleTemplateOption,
} from "../../api/client";
import { useIdentityStore } from "../../stores/identity";
import { preflightDesignAssetSourceFile } from "./source-file-preflight";
import {
  filterSemanticCategories,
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
const sourceFileChecking = ref(false);
const errorMessage = ref("");
const formError = ref("");
const formNotice = ref("");
const uploadStage = ref("");
const categoryLookupKeyword = ref("");
const roomLookup = ref("");
const zoneLookup = ref("");
const keyword = ref("");
const category = ref("");
const derivationFilter = ref("");
const statusFilter = ref("");
const styleFilter = ref("");
const currentPage = ref(1);
const pageSize = ref(20);
const createVisible = ref(false);
const sourceFile = ref<File | null>(null);
let sourceFileCheckSequence = 0;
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

const canWrite = computed(() => identity.hasPermission("design_asset:write"));
const canPublish = computed(() => identity.hasPermission("design_asset:publish"));
// 新建/编辑表单仅展示启用类别，避免选择停用类别后后端 422
const enabledCategories = computed(() =>
  semanticCategories.value.filter((item) => item.enabled),
);
const roomTypeOptions = computed(() => roomTypes.value);
const recommendedRoomOptions = roomTypeOptions;
const recommendedZoneOptions = computed(() => {
  const options = new Map<string, string>();
  for (const category of enabledCategories.value) {
    for (const context of category.recommended_contexts ?? []) {
      if ((!roomLookup.value || context.room_type_code === roomLookup.value) && context.zone_type_code) {
        options.set(context.zone_type_code, context.zone_type_label || context.zone_type_code);
      }
    }
  }
  return [...options.entries()]
    .map(([code, label]) => ({ code, label }))
    .sort((left, right) => left.label.localeCompare(right.label));
});
const filteredEnabledCategories = computed(() => {
  return filterSemanticCategories(enabledCategories.value, {
    keyword: categoryLookupKeyword.value,
    roomTypeCode: roomLookup.value,
    zoneTypeCode: zoneLookup.value,
    selectedCode: form.value.semantic_category,
  });
});
const selectedCategoryOutsideLookup = computed(() => {
  const selected = form.value.semantic_category;
  if (!selected) return false;
  return !filterSemanticCategories(enabledCategories.value, {
    keyword: categoryLookupKeyword.value,
    roomTypeCode: roomLookup.value,
    zoneTypeCode: zoneLookup.value,
  }).some((item) => item.code === selected);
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

function viewAllCategories() {
  categoryLookupKeyword.value = "";
  roomLookup.value = "";
  zoneLookup.value = "";
}

function openCreateDialog() {
  viewAllCategories();
  createVisible.value = true;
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
  formError.value = "";
  formNotice.value = "";
  if (!file) return;

  sourceFileChecking.value = true;
  try {
    const result = await preflightDesignAssetSourceFile(file);
    if (sequence !== sourceFileCheckSequence) return;
    if (result.ignoredArchiveMetadataCount > 0) {
      formNotice.value = `文件预检通过；已识别并会忽略 ${result.ignoredArchiveMetadataCount} 个 macOS 隐藏文件。`;
    }
  } catch (error) {
    if (sequence !== sourceFileCheckSequence) return;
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
  sourceFile.value = null;
  sourceFileChecking.value = false;
  formError.value = "";
  formNotice.value = "";
  uploadStage.value = "";
  viewAllCategories();
}

watch(roomLookup, (roomCode) => {
  if (
    zoneLookup.value
    && !recommendedZoneOptions.value.some((item) => item.code === zoneLookup.value)
  ) {
    zoneLookup.value = "";
  }
  if (!roomCode) zoneLookup.value = "";
});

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
    formError.value = "没有创建设计资产的权限";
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
    errorMessage.value = getErrorMessage(error, "设计资产加载失败");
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
      `确定下线设计资产「${asset.name}」吗？下线后资产将从可用列表移除，删除前必须先下线。`,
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
      `确定删除设计资产「${asset.name}」吗？删除后将从列表隐藏，已发布资产需要先下线。`,
      "删除设计资产",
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
    uploadStage.value = "检查文件";
    const preflightResult = await preflightDesignAssetSourceFile(file);
    if (!validateCreateForm()) return;
    formNotice.value = preflightResult.ignoredArchiveMetadataCount > 0
      ? `文件预检通过；已识别并会忽略 ${preflightResult.ignoredArchiveMetadataCount} 个 macOS 隐藏文件。`
      : "";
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
    const completedAsset = await completeDesignAssetSourceUpload(
      createdAsset.id,
      createdAsset.version.id,
      intent.id,
    );
    assets.value = [completedAsset, ...assets.value.filter((item) => item.id !== completedAsset.id)];
    currentPage.value = 1;
    createVisible.value = false;
    await router.push(`/admin/design-assets/${completedAsset.id}`);
  } catch (error) {
    if (createdAsset) {
      const sourceUploadReason = getErrorMessage(
        error,
        "源模型上传失败，请检查文件后重试",
      ).slice(0, 500);
      createVisible.value = false;
      await router.push({
        path: `/admin/design-assets/${createdAsset.id}`,
        query: { sourceUpload: "failed", sourceUploadReason },
      });
    } else {
      formError.value = getErrorMessage(error, "设计资产创建失败");
    }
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

.category-lookup {
  display: grid;
  grid-template-columns: minmax(180px, 1fr) 132px 132px auto;
  gap: 8px;
  align-items: center;
  margin-bottom: 8px;
}

.lookup-warning {
  margin-bottom: 8px;
  color: var(--color-warning);
}

.lookup-empty {
  margin-bottom: 8px;
}

.derived-field-hint {
  margin: 0 0 var(--spacing-card);
  color: var(--color-text-secondary);
  font-size: var(--font-size-caption);
  line-height: 1.5;
}

.design-asset-create-dialog :deep(.el-dialog__body) {
  padding-top: 4px;
  padding-bottom: 8px;
}

@media (max-width: 720px) {
  .category-lookup {
    grid-template-columns: minmax(0, 1fr) minmax(0, 1fr);
  }
}
</style>
