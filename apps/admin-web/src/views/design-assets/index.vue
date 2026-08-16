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
          placeholder="搜索名称或编码"
          size="small"
          style="width: 260px"
        />
        <el-select
          v-model="category"
          clearable
          placeholder="语义类别"
          size="small"
          style="width: 150px"
        >
          <el-option
            v-for="item in categoryOptions"
            :key="item.code"
            :label="item.label"
            :value="item.code"
          />
        </el-select>
        <el-button
          v-if="canWrite"
          class="create-button"
          type="primary"
          size="small"
          @click="createVisible = true"
        >
          新建设计资产
        </el-button>
      </div>
    </section>

    <section class="content-panel">
      <el-table
        :data="filteredAssets"
        v-loading="loading"
        class="data-table"
        empty-text="暂无设计资产"
      >
        <el-table-column label="资产" min-width="220">
          <template #default="{ row }">
            <router-link class="asset-name" :to="`/admin/design-assets/${row.id}`">
              {{ row.name }}
            </router-link>
            <div class="muted code-text">
              {{ row.code }} · {{ categoryLabel(row.semantic_category) }}
            </div>
          </template>
        </el-table-column>
        <el-table-column label="源模型" width="120">
          <template #default="{ row }">
            <span :class="['status-tag', row.source_ready ? 'success' : 'closed']">
              {{ row.source_ready ? "已入库" : "待上传" }}
            </span>
          </template>
        </el-table-column>
        <el-table-column label="自动派生" min-width="150">
          <template #default="{ row }">
            <div class="stack-cell">
              <span :class="['status-tag', derivationStatusClass(row.derivation_status)]">
                {{ derivationStatusLabel(row.derivation_status) }}
              </span>
              <span v-if="row.derivation_status === 'queued'" class="status-note">
                等待转换 Worker
              </span>
            </div>
          </template>
        </el-table-column>
        <el-table-column label="交付就绪" min-width="240">
          <template #default="{ row }">
            <div class="readiness-tags">
              <el-tag size="small" :type="row.catalog_ready ? 'success' : 'info'">
                目录{{ row.catalog_ready ? "就绪" : "待派生" }}
              </el-tag>
              <el-tag size="small" :type="row.mobile_ready ? 'success' : 'info'">
                小程序{{ row.mobile_ready ? "就绪" : "待派生" }}
              </el-tag>
              <el-tag size="small" :type="row.ai_ready ? 'success' : 'info'">
                AI{{ row.ai_ready ? "就绪" : "待派生" }}
              </el-tag>
            </div>
          </template>
        </el-table-column>
        <el-table-column label="状态" width="110">
          <template #default="{ row }">
            <span :class="['status-tag', assetStatusClass(row.status)]">
              {{ statusLabel(row.status) }}
            </span>
          </template>
        </el-table-column>
        <el-table-column label="版本" width="100">
          <template #default="{ row }">{{ row.working_content_version || "—" }}</template>
        </el-table-column>
        <el-table-column label="操作" width="160" fixed="right">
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
        <span class="footer-total">共 {{ filteredAssets.length }} 条</span>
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
        <el-form-item label="语义类别" required>
          <el-select
            v-model="form.semantic_category"
            data-field="semantic-category"
            filterable
            placeholder="请选择语义类别"
            style="width: 100%"
          >
            <el-option
              v-for="item in semanticCategories"
              :key="item.code"
              :label="`${item.label}（${item.code}）`"
              :value="item.code"
            />
          </el-select>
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
          type="primary"
          :loading="creating || sourceFileChecking"
          :disabled="sourceFileChecking"
          @click="createAsset"
        >
          {{ sourceFileChecking ? "检查文件" : uploadStage || "创建并上传" }}
        </el-button>
      </template>
    </el-dialog>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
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
  retireDesignAsset,
  uploadDesignAssetSourceFile,
  type CreateDesignAssetRequest,
  type DesignAsset,
  type DesignAssetSemanticCategory,
} from "../../api/client";
import { useIdentityStore } from "../../stores/identity";
import { preflightDesignAssetSourceFile } from "./source-file-preflight";

const router = useRouter();
const identity = useIdentityStore();
const assets = ref<DesignAsset[]>([]);
const semanticCategories = ref<DesignAssetSemanticCategory[]>([]);
const loading = ref(false);
const creating = ref(false);
const sourceFileChecking = ref(false);
const errorMessage = ref("");
const formError = ref("");
const formNotice = ref("");
const uploadStage = ref("");
const keyword = ref("");
const category = ref("");
const statusFilter = ref("");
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
const form = ref<CreateDesignAssetRequest>({
  name: "",
  semantic_category: "",
});

const canWrite = computed(() => identity.hasPermission("design_asset:write"));
const canPublish = computed(() => identity.hasPermission("design_asset:publish"));
const categoryOptions = computed(() => {
  const options = new Map(semanticCategories.value.map((item) => [item.code, item]));
  for (const asset of assets.value) {
    if (!options.has(asset.semantic_category)) {
      options.set(asset.semantic_category, {
        code: asset.semantic_category,
        label: asset.semantic_category,
      });
    }
  }
  return [...options.values()];
});
const filteredAssets = computed(() => assets.value.filter((item) => {
  const search = keyword.value.trim().toLowerCase();
  return (!search || item.name.toLowerCase().includes(search) || item.code.toLowerCase().includes(search))
    && (!category.value || item.semantic_category === category.value)
    && (!statusFilter.value || item.status === statusFilter.value);
}));

function countFor(status: string) {
  return status ? assets.value.filter((item) => item.status === status).length : assets.value.length;
}

function categoryLabel(code: string) {
  return categoryOptions.value.find((item) => item.code === code)?.label || code;
}

function statusLabel(status: string) {
  return ({
    draft: "草稿",
    active: "已发布",
    retired: "已下线",
    blocked: "已阻断",
  } as Record<string, string>)[status] || status;
}

function assetStatusClass(status: string) {
  return status === "active" ? "success" : status === "draft" ? "pending" : "closed";
}

function derivationStatusLabel(status: string) {
  return ({
    not_started: "未开始",
    queued: "已排队",
    inspecting: "检查源文件",
    normalizing: "标准化",
    deriving: "生成产物",
    validating: "自动检查",
    awaiting_review: "已完成",
    succeeded: "已完成",
    completed: "已完成",
    failed: "失败",
  } as Record<string, string>)[status] || status;
}

function derivationStatusClass(status: string) {
  if (["awaiting_review", "succeeded", "completed"].includes(status)) return "success";
  if (status === "failed") return "failed";
  if (status === "not_started") return "closed";
  return "processing";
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
  };
  sourceFile.value = null;
  sourceFileChecking.value = false;
  formError.value = "";
  formNotice.value = "";
  uploadStage.value = "";
}

function sourceMimeType(file: File) {
  const name = file.name.toLowerCase();
  if (name.endsWith(".zip")) return "application/zip";
  if (name.endsWith(".obj")) return "model/obj";
  return "application/octet-stream";
}

function createIdempotencyKey() {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
    return `source-${crypto.randomUUID()}`;
  }
  return `source-${Date.now()}-${Math.random().toString(36).slice(2)}`;
}

function validateCreateForm(): File | null {
  if (!form.value.name.trim() || !form.value.semantic_category) {
    formError.value = "请填写名称并选择语义类别";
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
  try {
    const [assetRows, categoryCatalog] = await Promise.all([
      listDesignAssets(),
      getDesignAssetSemanticCategories(),
    ]);
    assets.value = assetRows;
    semanticCategories.value = categoryCatalog.categories;
    errorMessage.value = "";
  } catch (error) {
    errorMessage.value = getErrorMessage(error, "设计资产加载失败");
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
    formNotice.value = preflightResult.ignoredArchiveMetadataCount > 0
      ? `文件预检通过；已识别并会忽略 ${preflightResult.ignoredArchiveMetadataCount} 个 macOS 隐藏文件。`
      : "";
    uploadStage.value = "创建草稿";
    createdAsset = await createDesignAsset({
      name: form.value.name.trim(),
      semantic_category: form.value.semantic_category,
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
        idempotency_key: createIdempotencyKey(),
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
</style>
