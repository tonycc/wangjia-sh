<template>
  <section class="ops-page design-asset-detail" v-loading="loading">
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
    <el-alert
      v-if="sourceUploadWarning"
      :title="sourceUploadWarning"
      type="warning"
      show-icon
      @close="sourceUploadWarning = ''"
    />

    <template v-if="asset">
      <section class="content-panel asset-summary">
        <div class="asset-summary-heading">
          <div>
            <p class="eyebrow">{{ asset.code }} · {{ asset.semantic_category }}</p>
            <h2>{{ asset.name }}</h2>
            <p class="muted">工作版本 {{ asset.working_content_version || "—" }}</p>
          </div>
          <div class="summary-actions">
            <span :class="['status-tag', asset.status === 'active' ? 'success' : 'pending']">
              {{ statusLabel(asset.status) }}
            </span>
            <span :class="['status-tag', derivationStatusClass(asset.derivation_status)]">
              {{ derivationStatusLabel(asset.derivation_status) }}
            </span>
            <el-button size="small" :loading="loading" @click="load">刷新</el-button>
          </div>
        </div>

        <div class="summary-grid">
          <div>
            <span class="label">源模型</span>
            <strong>{{ asset.source_ready ? "已入库" : "待上传" }}</strong>
          </div>
          <div>
            <span class="label">自动派生</span>
            <strong>{{ derivationStatusLabel(asset.derivation_status) }}</strong>
          </div>
          <div>
            <span class="label">质量审核</span>
            <strong>{{ qualityLabel(asset.quality_status) }}</strong>
          </div>
          <div>
            <span class="label">识别尺寸</span>
            <strong>{{ dimensionLabel }}</strong>
          </div>
        </div>
      </section>

      <section v-if="asset.version && !asset.version.source" class="content-panel">
        <div class="section-heading">
          <div>
            <h3>上传源模型</h3>
            <p class="muted">源文件入库后自动生成审核所需的 2D、3D 与 AI 辅助产物。</p>
          </div>
          <span class="status-tag closed">待上传</span>
        </div>
        <div class="source-empty">
          <el-empty description="当前版本尚未上传源模型" :image-size="80" />
          <div v-if="canWrite && asset.status === 'draft'" class="source-upload">
            <input
              :key="sourceInputKey"
              class="file-input"
              type="file"
              accept=".fbx,.obj,.zip,model/obj,text/plain,application/zip,application/octet-stream"
              :disabled="uploadingSource"
              @change="selectSourceFile"
            />
            <el-button
              type="primary"
              :loading="uploadingSource || sourceFileChecking"
              :disabled="!sourceFile || sourceFileChecking || !!sourceFileError"
              @click="uploadSource"
            >
              {{ sourceFileChecking ? "检查文件" : sourceUploadStage || "上传源模型" }}
            </el-button>
            <p v-if="sourceFileError" class="danger-note source-file-feedback" role="alert">
              {{ sourceFileError }}
            </p>
            <p v-if="sourceFileNotice" class="field-hint source-file-feedback">
              {{ sourceFileNotice }}
            </p>
            <p class="field-hint">
              支持 Binary FBX、OBJ，或仅含一个 FBX/OBJ、MTL 与本地贴图的 ZIP，最大 200 MiB。
              OBJ 没有单位元数据，系统会在米、厘米、毫米中自动推断，仍建议按真实尺寸导出。
            </p>
          </div>
        </div>
      </section>

      <div v-if="asset.version?.source" class="review-workspace">
        <section class="content-panel preview-panel">
          <div class="section-heading">
            <div>
              <h3>资产预览</h3>
              <p class="muted">先查看小程序 3D、2D 平面图与外观参考，再提交质量结论。</p>
            </div>
            <span class="muted">签名链接有效期 10 分钟</span>
          </div>

          <el-alert
            v-if="latestJob?.status === 'failed'"
            class="preview-alert"
            :title="latestJob.error_message || '自动派生失败，请查看技术信息后重试。'"
            type="error"
            :closable="false"
            show-icon
          >
            <template #default>
              <el-button
                v-if="latestJob.retryable && canWrite && asset.status === 'draft'"
                size="small"
                type="primary"
                data-action="retry-derivation"
                :loading="retryingJobId === latestJob.id"
                @click="retryDerivation(latestJob)"
              >
                重新派生
              </el-button>
            </template>
          </el-alert>

          <div v-if="previewItems.length" class="preview-selector" aria-label="选择预览产物">
            <button
              v-for="item in previewItems"
              :key="item.key"
              type="button"
              class="preview-option"
              :class="{ active: item.key === selectedPreviewKey }"
              :aria-pressed="item.key === selectedPreviewKey"
              :data-preview-purpose="item.artifact.purpose"
              @click="selectPreview(item.key)"
            >
              <span>{{ item.label }}</span>
              <small>{{ formatSize(item.artifact.byte_size) }}</small>
            </button>
          </div>

          <div class="preview-stage">
            <DesignAssetModelViewer
              v-if="selectedPreview?.kind === 'model' && selectedPreview.artifact.preview_url"
              :key="selectedPreview.artifact.preview_url"
              :src="selectedPreview.artifact.preview_url"
              :alt="`${asset.name} ${selectedPreview.label}`"
              @refresh="refreshPreview"
            />
            <el-image
              v-else-if="selectedPreview?.kind === 'image' && selectedPreview.artifact.preview_url"
              class="asset-image-preview"
              :src="selectedPreview.artifact.preview_url"
              :alt="`${asset.name} ${selectedPreview.label}`"
              fit="contain"
              preview-teleported
              @error="handlePreviewImageError"
            />
            <el-empty v-else :description="previewEmptyMessage" :image-size="96" />
          </div>

          <el-alert
            v-if="previewError"
            :title="previewError"
            type="error"
            :closable="false"
            show-icon
          >
            <template #default>
              <el-button size="small" @click="refreshPreview">刷新预览链接</el-button>
            </template>
          </el-alert>

          <div v-if="selectedPreview" class="preview-caption">
            <div>
              <strong>{{ selectedPreview.label }}</strong>
              <span class="muted">{{ artifactMetricLabel(selectedPreview.artifact) }}</span>
            </div>
            <span
              :class="[
                'status-tag',
                selectedPreview.artifact.quality_status === 'passed' ? 'success' : 'failed',
              ]"
            >
              {{ qualityLabel(selectedPreview.artifact.quality_status) }}
            </span>
          </div>
        </section>

        <aside class="content-panel review-panel">
          <div class="section-heading">
            <div>
              <h3>质量审核</h3>
              <p class="muted">审核通过后将立即发布当前版本。</p>
            </div>
            <span :class="['status-tag', qualityStatusClass(asset.quality_status)]">
              {{ qualityLabel(asset.quality_status) }}
            </span>
          </div>

          <div class="delivery-readiness" aria-label="交付就绪状态">
            <span :class="['status-tag', asset.catalog_ready ? 'success' : 'closed']">
              目录{{ asset.catalog_ready ? "就绪" : "待派生" }}
            </span>
            <span :class="['status-tag', asset.mobile_ready ? 'success' : 'closed']">
              小程序{{ asset.mobile_ready ? "就绪" : "待派生" }}
            </span>
            <span :class="['status-tag', asset.ai_ready ? 'success' : 'closed']">
              AI{{ asset.ai_ready ? "就绪" : "待派生" }}
            </span>
          </div>

          <ul class="audit-checklist">
            <li>
              <div>
                <strong>3D 交互预览</strong>
                <span>检查比例、轮廓、朝向与明显破面</span>
              </div>
              <span :class="['status-tag', hasModelPreview ? 'success' : 'closed']">
                {{ hasModelPreview ? "可查看" : "缺失" }}
              </span>
            </li>
            <li>
              <div>
                <strong>2D 平面图</strong>
                <span>检查俯视轮廓与透明背景</span>
              </div>
              <span :class="['status-tag', hasPlanPreview ? 'success' : 'closed']">
                {{ hasPlanPreview ? "可查看" : "缺失" }}
              </span>
            </li>
            <li>
              <div>
                <strong>外观参考图</strong>
                <span>检查材质、贴图与主要视角</span>
              </div>
              <span :class="['status-tag', hasAppearancePreview ? 'success' : 'closed']">
                {{ hasAppearancePreview ? "可查看" : "缺失" }}
              </span>
            </li>
            <li>
              <div>
                <strong>服务端自动检查</strong>
                <span>{{ artifactCount }} 个产物的大小与复杂度门禁</span>
              </div>
              <span :class="['status-tag', automaticValidationPassed ? 'success' : 'failed']">
                {{ automaticValidationPassed ? "已通过" : "未通过" }}
              </span>
            </li>
          </ul>

          <div v-if="reviewAvailable" class="review-actions">
            <el-button type="success" data-action="open-review-pass" @click="openReview('passed')">
              审核通过并发布
            </el-button>
            <el-button type="danger" plain data-action="open-review-fail" @click="openReview('failed')">
              标记不通过
            </el-button>
          </div>
          <el-alert
            v-else
            :title="reviewBlockReason"
            type="info"
            :closable="false"
            show-icon
          />
        </aside>
      </div>

      <section v-if="asset.version" class="content-panel technical-panel">
        <div class="section-heading">
          <div>
            <h3>技术信息</h3>
            <p class="muted">源文件、任务、产物指标和报告默认收起，需要排障时再展开。</p>
          </div>
        </div>

        <el-collapse v-model="technicalSections" class="technical-collapse">
          <el-collapse-item name="source">
            <template #title>
              <div class="collapse-title">
                <strong>源文件与标准化信息</strong>
                <span class="muted">{{ asset.version.source?.file_name || "未上传" }}</span>
              </div>
            </template>
            <div v-if="asset.version.source" class="source-details">
              <div>
                <span class="label">文件</span>
                <strong>
                  {{ asset.version.source.file_name }} ·
                  {{ asset.version.source.format.toUpperCase() }} ·
                  {{ formatSize(asset.version.source.byte_size) }}
                </strong>
              </div>
              <div>
                <span class="label">识别尺寸</span>
                <strong>{{ dimensionLabel }}</strong>
              </div>
              <div>
                <span class="label">标准坐标</span>
                <strong>
                  v{{ asset.version.canonical_frame_version || "—" }} ·
                  前方 {{ asset.version.canonical_forward_axis || "—" }}
                </strong>
              </div>
              <div class="wide-field">
                <span class="label">SHA-256</span>
                <code class="code-text evidence-path">{{ asset.version.source.content_hash }}</code>
              </div>
              <div class="wide-field">
                <span class="label">私有对象键</span>
                <code class="code-text evidence-path">{{ asset.version.source.object_path }}</code>
              </div>
            </div>
            <el-empty v-else description="当前版本尚未上传源模型" :image-size="72" />
          </el-collapse-item>

          <el-collapse-item name="jobs">
            <template #title>
              <div class="collapse-title">
                <strong>自动派生任务</strong>
                <span class="muted">{{ asset.version.derivation_jobs.length }} 条记录</span>
              </div>
            </template>
            <el-table
              v-if="asset.version.derivation_jobs.length"
              :data="asset.version.derivation_jobs"
              class="data-table"
              size="small"
            >
              <el-table-column label="状态" width="120">
                <template #default="{ row }">
                  <span :class="['status-tag', derivationStatusClass(row.status)]">
                    {{ derivationStatusLabel(row.status) }}
                  </span>
                </template>
              </el-table-column>
              <el-table-column label="当前阶段" min-width="150">
                <template #default="{ row }">{{ jobStageLabel(row.current_stage) }}</template>
              </el-table-column>
              <el-table-column label="尝试次数" width="100">
                <template #default="{ row }">{{ row.attempt_count }} / {{ row.max_attempts }}</template>
              </el-table-column>
              <el-table-column label="创建时间" width="170">
                <template #default="{ row }">{{ formatDateTime(row.created_at) }}</template>
              </el-table-column>
              <el-table-column label="结果" min-width="220">
                <template #default="{ row }">
                  <div v-if="row.error_message" class="stack-cell">
                    <code v-if="row.error_code" class="code-text">{{ row.error_code }}</code>
                    <span class="danger-note">{{ row.error_message }}</span>
                  </div>
                  <span v-else class="muted">{{ jobResultLabel(row.status) }}</span>
                </template>
              </el-table-column>
              <el-table-column v-if="canWrite" label="操作" width="100" fixed="right">
                <template #default="{ row }">
                  <el-button
                    v-if="row.retryable && asset.status === 'draft'"
                    link
                    type="primary"
                    size="small"
                    data-action="retry-derivation"
                    :loading="retryingJobId === row.id"
                    @click="retryDerivation(row)"
                  >
                    重新派生
                  </el-button>
                  <span v-else class="muted">—</span>
                </template>
              </el-table-column>
            </el-table>
            <el-empty v-else description="上传源模型后会自动创建派生任务" :image-size="72" />
          </el-collapse-item>

          <el-collapse-item name="artifacts">
            <template #title>
              <div class="collapse-title">
                <strong>派生产物指标</strong>
                <span class="muted">{{ artifactCount }} 个产物</span>
              </div>
            </template>
            <el-table
              v-if="asset.version.artifacts.length"
              :data="asset.version.artifacts"
              class="data-table"
              size="small"
            >
              <el-table-column type="expand" width="44">
                <template #default="{ row }">
                  <div class="artifact-expand">
                    <div>
                      <span class="label">内容哈希</span>
                      <code class="code-text evidence-path">{{ row.content_hash }}</code>
                    </div>
                    <div>
                      <span class="label">私有对象键</span>
                      <code class="code-text evidence-path">{{ row.object_path }}</code>
                    </div>
                  </div>
                </template>
              </el-table-column>
              <el-table-column label="用途" min-width="190">
                <template #default="{ row }">
                  <div class="stack-cell">
                    <strong>{{ artifactPurposeLabel(row.purpose) }}</strong>
                    <code class="code-text">{{ row.purpose }} · {{ row.variant }}</code>
                  </div>
                </template>
              </el-table-column>
              <el-table-column label="格式与大小" width="150">
                <template #default="{ row }">
                  {{ row.format.toUpperCase() }} · {{ formatSize(row.byte_size) }}
                </template>
              </el-table-column>
              <el-table-column label="关键指标" min-width="260">
                <template #default="{ row }">{{ artifactMetricLabel(row) }}</template>
              </el-table-column>
              <el-table-column label="检查" width="100">
                <template #default="{ row }">
                  <span :class="['status-tag', row.quality_status === 'passed' ? 'success' : 'failed']">
                    {{ qualityLabel(row.quality_status) }}
                  </span>
                </template>
              </el-table-column>
            </el-table>
            <el-empty v-else description="尚未生成派生产物" :image-size="72" />
          </el-collapse-item>

          <el-collapse-item name="reports">
            <template #title>
              <div class="collapse-title">
                <strong>自动检查报告</strong>
                <span class="muted">{{ asset.version.validation_reports.length }} 份报告</span>
              </div>
            </template>
            <el-table
              v-if="asset.version.validation_reports.length"
              :data="asset.version.validation_reports"
              class="data-table"
              size="small"
            >
              <el-table-column label="报告" min-width="220">
                <template #default="{ row }">
                  <div class="stack-cell">
                    <strong>{{ row.report_key }}</strong>
                    <span class="muted">{{ row.scope }}</span>
                  </div>
                </template>
              </el-table-column>
              <el-table-column label="结果" width="100">
                <template #default="{ row }">
                  <span :class="['status-tag', row.status === 'passed' ? 'success' : 'failed']">
                    {{ row.status === "passed" ? "已通过" : "未通过" }}
                  </span>
                </template>
              </el-table-column>
              <el-table-column label="关键指标" min-width="300">
                <template #default="{ row }">
                  <div class="stack-cell">
                    <span>{{ validationMetricLabel(row.metrics) }}</span>
                    <span v-if="row.issues.length" class="danger-note">
                      {{ validationIssueLabel(row.issues) }}
                    </span>
                  </div>
                </template>
              </el-table-column>
              <el-table-column label="报告哈希" min-width="260">
                <template #default="{ row }">
                  <code class="code-text evidence-path">{{ row.report_hash }}</code>
                </template>
              </el-table-column>
            </el-table>
            <el-empty v-else description="尚无自动检查报告" :image-size="72" />
          </el-collapse-item>

          <el-collapse-item v-if="asset.version.lods.length" name="legacy">
            <template #title>
              <div class="collapse-title">
                <strong>历史交付文件</strong>
                <span class="muted">{{ asset.version.lods.length }} 个兼容文件</span>
              </div>
            </template>
            <p class="muted legacy-note">
              旧版 2D / preview / render 文件仅供兼容查看，不再作为新建入口。
            </p>
            <div class="lod-grid">
              <div v-for="lod in asset.version.lods" :key="lod.id" class="lod-card">
                <div class="lod-card-title">
                  <strong>{{ legacyPurposeLabel(lod.purpose) }}</strong>
                  <span :class="['status-tag', lod.quality_status === 'passed' ? 'success' : 'pending']">
                    {{ qualityLabel(lod.quality_status) }}
                  </span>
                </div>
                <el-image
                  v-if="lod.purpose === 'plan_2d' && lod.preview_url"
                  class="lod-preview"
                  :src="lod.preview_url"
                  fit="contain"
                  preview-teleported
                />
                <div v-else class="lod-placeholder">
                  {{ lod.format.toUpperCase() }} · {{ formatSize(lod.byte_size) }}
                </div>
              </div>
            </div>
          </el-collapse-item>
        </el-collapse>
      </section>
    </template>

    <el-dialog
      v-model="reviewDialogVisible"
      :title="reviewDecision === 'passed' ? '审核通过并发布' : '标记质量不通过'"
      width="520px"
      destroy-on-close
    >
      <el-form label-position="top">
        <el-form-item :label="reviewDecision === 'failed' ? '不通过原因' : '审核备注（可选）'">
          <el-input
            v-model="reviewNote"
            type="textarea"
            :rows="4"
            :placeholder="
              reviewDecision === 'failed'
                ? '请说明比例、网格、材质、贴图或平面图存在的问题'
                : '可记录本次人工检查的重点'
            "
          />
          <p v-if="reviewDecision === 'failed'" class="field-hint">不通过时必须填写原因。</p>
        </el-form-item>
        <el-checkbox v-model="reviewAcknowledged">
          我已查看当前可用的 3D 预览、2D 平面图和外观参考图，并确认本次审核结论
        </el-checkbox>
      </el-form>
      <template #footer>
        <el-button @click="reviewDialogVisible = false">取消</el-button>
        <el-button
          :type="reviewDecision === 'passed' ? 'success' : 'danger'"
          :loading="reviewSubmitting"
          :disabled="reviewSubmitDisabled"
          data-action="submit-review"
          @click="submitReview"
        >
          {{ reviewDecision === "passed" ? "确认通过并发布" : "确认不通过" }}
        </el-button>
      </template>
    </el-dialog>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref, watch } from "vue";
import { useRoute, useRouter } from "vue-router";
import DesignAssetModelViewer from "../../components/design-assets/DesignAssetModelViewer.vue";
import {
  completeDesignAssetSourceUpload,
  createDesignAssetSourceUploadIntent,
  getDesignAsset,
  getErrorMessage,
  retryDesignAssetDerivationJob,
  reviewDesignAsset,
  uploadDesignAssetSourceFile,
  type DesignAsset,
  type DesignAssetArtifact,
  type DesignAssetDerivationJob,
} from "../../api/client";
import { useIdentityStore } from "../../stores/identity";
import {
  preflightDesignAssetSourceFile,
  SourceFilePreflightError,
} from "./source-file-preflight";

interface PreviewItem {
  key: string;
  label: string;
  kind: "model" | "image";
  artifact: DesignAssetArtifact;
}

const route = useRoute();
const router = useRouter();
const identity = useIdentityStore();
const asset = ref<DesignAsset | null>(null);
const loading = ref(false);
const uploadingSource = ref(false);
const sourceFileChecking = ref(false);
const retryingJobId = ref("");
const errorMessage = ref("");
const successMessage = ref("");
const sourceUploadWarning = ref("");
const sourceUploadStage = ref("");
const sourceFile = ref<File | null>(null);
const sourceFileError = ref("");
const sourceFileNotice = ref("");
const sourceInputKey = ref(0);
const technicalSections = ref<string[]>([]);
const selectedPreviewKey = ref("");
const previewError = ref("");
const reviewDialogVisible = ref(false);
const reviewDecision = ref<"passed" | "failed">("passed");
const reviewNote = ref("");
const reviewAcknowledged = ref(false);
const reviewSubmitting = ref(false);
let sourceFileCheckSequence = 0;

const canWrite = computed(() => identity.hasPermission("design_asset:write"));
const canReview = computed(() => identity.hasPermission("design_asset:review"));
const artifacts = computed(() => asset.value?.version?.artifacts || []);
const latestJob = computed(() => asset.value?.version?.derivation_jobs[0] || null);
const artifactCount = computed(() => artifacts.value.length);

const previewItems = computed<PreviewItem[]>(() => {
  const purposeOrder: Record<string, number> = {
    preview_lod1: 0,
    preview_lod2: 1,
    plan_2d: 2,
    appearance_ref: 3,
    canonical: 4,
    ai_control: 5,
  };
  const variantOrder: Record<string, number> = {
    iso: 0,
    front: 1,
    right: 2,
    back: 3,
    default: 4,
  };
  return artifacts.value
    .filter((item) => item.preview_url && ["glb", "png", "webp"].includes(item.format))
    .sort((left, right) => {
      const purposeDifference = (purposeOrder[left.purpose] ?? 99)
        - (purposeOrder[right.purpose] ?? 99);
      if (purposeDifference) return purposeDifference;
      return (variantOrder[left.variant] ?? 99) - (variantOrder[right.variant] ?? 99);
    })
    .map((artifact) => ({
      key: `${artifact.purpose}:${artifact.variant}`,
      label: artifactPreviewLabel(artifact),
      kind: artifact.format === "glb" ? "model" : "image",
      artifact,
    }));
});

const selectedPreview = computed(
  () => previewItems.value.find((item) => item.key === selectedPreviewKey.value) || null,
);
const hasModelPreview = computed(() =>
  previewItems.value.some(
    (item) => item.kind === "model"
      && ["preview_lod1", "preview_lod2"].includes(item.artifact.purpose),
  ),
);
const hasPlanPreview = computed(() =>
  previewItems.value.some((item) => item.artifact.purpose === "plan_2d"),
);
const hasAppearancePreview = computed(() =>
  previewItems.value.some((item) => item.artifact.purpose === "appearance_ref"),
);
const automaticValidationPassed = computed(
  () => artifacts.value.length > 0
    && artifacts.value.every((item) => item.quality_status === "passed"),
);
const dimensionLabel = computed(() => {
  const version = asset.value?.version;
  if (!version?.width_mm || !version.depth_mm || !version.height_mm) return "待识别";
  return `${formatMillimeters(version.width_mm)} × ${formatMillimeters(version.depth_mm)} × ${formatMillimeters(version.height_mm)} mm`;
});
const previewEmptyMessage = computed(() => {
  if (asset.value?.derivation_status === "failed") return "自动派生失败，暂时没有可审核的预览";
  if (["queued", "processing"].includes(asset.value?.derivation_status || "")) {
    return "模型正在转换，完成后会自动显示预览";
  }
  return "当前版本没有可访问的预览产物";
});
const reviewAvailable = computed(
  () => Boolean(
    asset.value?.status === "draft"
      && canReview.value
      && asset.value.catalog_ready
      && asset.value.mobile_ready
      && hasModelPreview.value
      && hasPlanPreview.value,
  ),
);
const reviewBlockReason = computed(() => {
  if (asset.value?.status !== "draft") return "当前版本已经结束草稿审核。";
  if (!canReview.value) return "当前账号没有设计资产审核权限。";
  if (!asset.value?.catalog_ready) return "等待标准化主模型、尺寸与坐标信息完成自动检查。";
  if (!asset.value?.mobile_ready) return "等待小程序 2D 与双 LOD 产物完成自动检查。";
  if (!hasModelPreview.value || !hasPlanPreview.value) return "预览链接不可用，请刷新页面后重试。";
  return "当前状态暂不可审核。";
});
const reviewSubmitDisabled = computed(
  () => !reviewAcknowledged.value
    || (reviewDecision.value === "failed" && !reviewNote.value.trim()),
);

watch(
  previewItems,
  (items) => {
    if (!items.some((item) => item.key === selectedPreviewKey.value)) {
      selectedPreviewKey.value = items[0]?.key || "";
    }
  },
  { immediate: true },
);

function statusLabel(status: string) {
  return ({
    draft: "草稿",
    active: "已发布",
    retired: "已下线",
    blocked: "已阻断",
  } as Record<string, string>)[status] || status;
}

function qualityLabel(status: string) {
  return ({
    pending: "待审核",
    passed: "已通过",
    failed: "未通过",
  } as Record<string, string>)[status] || status;
}

function qualityStatusClass(status: string) {
  if (status === "passed") return "success";
  if (status === "failed") return "failed";
  return "pending";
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
    processing: "处理中",
    failed: "失败",
  } as Record<string, string>)[status] || status;
}

function derivationStatusClass(status: string) {
  if (["awaiting_review", "succeeded", "completed"].includes(status)) return "success";
  if (status === "failed") return "failed";
  if (status === "not_started") return "closed";
  return "processing";
}

function jobStageLabel(stage: string) {
  return ({
    queued: "等待转换 Worker",
    downloading: "下载源对象",
    extracting: "安全解包",
    converting: "模型转换",
    uploading: "上传派生产物",
    finalizing: "登记产物证据",
    inspecting: "检查源文件",
    normalizing: "标准化坐标与材质",
    deriving: "生成用途产物",
    validating: "检查大小与质量",
    awaiting_review: "自动派生完成",
    completed: "已完成",
    failed: "失败",
  } as Record<string, string>)[stage] || stage;
}

function jobResultLabel(status: string) {
  if (status === "queued") return "任务已登记，等待转换 Worker 消费";
  if (["awaiting_review", "succeeded", "completed"].includes(status)) {
    return "派生产物已生成并登记";
  }
  return "暂无错误";
}

function artifactPurposeLabel(purpose: string) {
  return ({
    canonical: "标准化主模型",
    plan_2d: "2D 平面图",
    preview_lod1: "小程序标准预览",
    preview_lod2: "小程序轻量预览",
    ai_control: "AI 控制模型",
    appearance_ref: "外观参考图",
  } as Record<string, string>)[purpose] || purpose;
}

function artifactPreviewLabel(artifact: DesignAssetArtifact) {
  if (artifact.purpose === "preview_lod1") return "3D 标准预览";
  if (artifact.purpose === "preview_lod2") return "3D 轻量预览";
  if (artifact.purpose === "plan_2d") return "2D 平面图";
  if (artifact.purpose === "canonical") return "标准模型（大文件）";
  if (artifact.purpose === "ai_control") return "AI 控制模型";
  const variants: Record<string, string> = {
    iso: "外观·等轴测",
    front: "外观·正面",
    right: "外观·右侧",
    back: "外观·背面",
  };
  return variants[artifact.variant] || `外观·${artifact.variant}`;
}

function artifactMetricLabel(artifact: DesignAssetArtifact) {
  const metrics: string[] = [];
  if (artifact.triangle_count != null) metrics.push(`${artifact.triangle_count.toLocaleString()} 三角面`);
  if (artifact.material_count != null) metrics.push(`${artifact.material_count} 材质`);
  if (artifact.draw_call_count != null) metrics.push(`${artifact.draw_call_count} Draw Call`);
  if (artifact.max_texture_edge_px != null) {
    metrics.push(`贴图最长边 ${artifact.max_texture_edge_px}px`);
  }
  if (artifact.max_image_edge_px != null) {
    metrics.push(`图片最长边 ${artifact.max_image_edge_px}px`);
  }
  return metrics.join(" · ") || "无额外复杂度指标";
}

function validationMetricLabel(metrics: Record<string, unknown>) {
  const labels: Array<[string, string]> = [
    ["attempt_count", "失败尝试"],
    ["byte_size", "字节"],
    ["triangle_count", "三角面"],
    ["draw_call_count", "Draw Call"],
    ["max_texture_edge_px", "贴图最长边"],
    ["max_image_edge_px", "图片最长边"],
  ];
  const values = labels
    .filter(([key]) => metrics[key] !== null && metrics[key] !== undefined)
    .map(([key, label]) => `${label} ${String(metrics[key])}`);
  return values.join(" · ") || "无异常";
}

function validationIssueLabel(issues: unknown[]) {
  return issues
    .map((issue) => {
      if (!issue || typeof issue !== "object") return String(issue);
      const item = issue as Record<string, unknown>;
      const code = typeof item.code === "string" ? item.code : "VALIDATION_FAILED";
      const message = typeof item.message === "string" ? item.message : "自动检查未通过";
      return `${code}：${message}`;
    })
    .join("；");
}

function legacyPurposeLabel(purpose: string) {
  return purpose === "plan_2d" ? "2D 彩平图" : purpose === "preview" ? "旧预览 3D" : "旧渲染 3D";
}

function formatSize(size?: number | null) {
  if (!size) return "—";
  if (size >= 1024 * 1024) return `${(size / 1024 / 1024).toFixed(1)} MiB`;
  return `${Math.max(1, Math.round(size / 1024))} KiB`;
}

function formatMillimeters(value: number) {
  return Number.isInteger(value) ? String(value) : value.toFixed(1);
}

function formatDateTime(value: string) {
  return value ? value.replace("T", " ").replace("Z", "").slice(0, 16) : "—";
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

function selectPreview(key: string) {
  selectedPreviewKey.value = key;
  previewError.value = "";
}

function handlePreviewImageError() {
  previewError.value = "图片预览链接可能已过期，请刷新预览链接后重试。";
}

async function refreshPreview() {
  previewError.value = "";
  await load();
}

async function selectSourceFile(event: Event) {
  const file = (event.target as HTMLInputElement).files?.[0] || null;
  const sequence = ++sourceFileCheckSequence;
  sourceFile.value = file;
  errorMessage.value = "";
  sourceFileError.value = "";
  sourceFileNotice.value = "";
  if (!file) return;

  sourceFileChecking.value = true;
  try {
    const result = await preflightDesignAssetSourceFile(file);
    if (sequence !== sourceFileCheckSequence) return;
    if (result.ignoredArchiveMetadataCount > 0) {
      sourceFileNotice.value = `文件预检通过；已识别并会忽略 ${result.ignoredArchiveMetadataCount} 个 macOS 隐藏文件。`;
    }
  } catch (error) {
    if (sequence !== sourceFileCheckSequence) return;
    sourceFileError.value = getErrorMessage(error, "源模型文件预检失败，请重新选择文件");
  } finally {
    if (sequence === sourceFileCheckSequence) sourceFileChecking.value = false;
  }
}

async function load() {
  loading.value = true;
  try {
    asset.value = await getDesignAsset(String(route.params.id));
    errorMessage.value = "";
  } catch (error) {
    errorMessage.value = getErrorMessage(error, "资产加载失败");
  } finally {
    loading.value = false;
  }
}

async function uploadSource() {
  const file = sourceFile.value;
  if (!file || !asset.value?.version) return;
  uploadingSource.value = true;
  try {
    sourceUploadStage.value = "检查文件";
    const preflightResult = await preflightDesignAssetSourceFile(file);
    sourceFileError.value = "";
    sourceFileNotice.value = preflightResult.ignoredArchiveMetadataCount > 0
      ? `文件预检通过；已识别并会忽略 ${preflightResult.ignoredArchiveMetadataCount} 个 macOS 隐藏文件。`
      : "";
    sourceUploadStage.value = "申请直传";
    const intent = await createDesignAssetSourceUploadIntent(
      asset.value.id,
      asset.value.version.id,
      {
        file_name: file.name,
        mime_type: sourceMimeType(file),
        byte_size: file.size,
        idempotency_key: createIdempotencyKey(),
      },
    );
    sourceUploadStage.value = "上传中";
    await uploadDesignAssetSourceFile(intent, file);
    sourceUploadStage.value = "校验入库";
    asset.value = await completeDesignAssetSourceUpload(
      asset.value.id,
      asset.value.version.id,
      intent.id,
    );
    sourceFile.value = null;
    sourceFileCheckSequence += 1;
    sourceInputKey.value += 1;
    sourceFileError.value = "";
    sourceFileNotice.value = "";
    sourceUploadWarning.value = "";
    errorMessage.value = "";
    await router.replace({ path: route.path });
  } catch (error) {
    if (error instanceof SourceFilePreflightError) {
      sourceFileError.value = error.message;
    } else {
      errorMessage.value = getErrorMessage(error, "源模型上传失败，请检查文件后重试");
    }
  } finally {
    uploadingSource.value = false;
    sourceUploadStage.value = "";
  }
}

async function retryDerivation(job: DesignAssetDerivationJob) {
  if (!asset.value?.version || !canWrite.value || !job.retryable) return;
  retryingJobId.value = job.id;
  try {
    await retryDesignAssetDerivationJob(asset.value.id, asset.value.version.id, job.id);
    await load();
    successMessage.value = "失败任务已重新排队，转换 Worker 将继续处理。";
    errorMessage.value = "";
  } catch (error) {
    errorMessage.value = getErrorMessage(error, "模型派生重试失败，请检查任务状态后重试");
  } finally {
    retryingJobId.value = "";
  }
}

function openReview(decision: "passed" | "failed") {
  if (!reviewAvailable.value) return;
  reviewDecision.value = decision;
  reviewNote.value = "";
  reviewAcknowledged.value = false;
  reviewDialogVisible.value = true;
}

async function submitReview() {
  if (!asset.value?.version || reviewSubmitDisabled.value) return;
  reviewSubmitting.value = true;
  try {
    asset.value = await reviewDesignAsset(asset.value.id, asset.value.version.id, {
      decision: reviewDecision.value,
      note: reviewNote.value.trim() || undefined,
    });
    successMessage.value = reviewDecision.value === "passed"
      ? "质量审核已通过，当前版本已发布。"
      : "已记录质量不通过结论。";
    errorMessage.value = "";
    reviewDialogVisible.value = false;
  } catch (error) {
    errorMessage.value = getErrorMessage(error, "审核提交失败");
  } finally {
    reviewSubmitting.value = false;
  }
}

onMounted(() => {
  if (route.query.sourceUpload === "failed") {
    const queryReason = Array.isArray(route.query.sourceUploadReason)
      ? route.query.sourceUploadReason[0]
      : route.query.sourceUploadReason;
    sourceUploadWarning.value = typeof queryReason === "string" && queryReason.trim()
      ? `资产草稿已创建，但源模型未入库：${queryReason.trim()}。请在本页重新选择文件上传。`
      : "资产草稿已创建，但源模型上传未完成，请在本页重新选择文件上传。";
  }
  void load();
});
</script>

<style scoped>
.design-asset-detail {
  color: var(--color-text-primary);
}

.asset-summary,
.preview-panel,
.review-panel,
.technical-panel {
  min-width: 0;
}

.asset-summary-heading,
.section-heading,
.summary-actions,
.preview-caption,
.lod-card-title {
  display: flex;
  align-items: center;
}

.asset-summary-heading,
.section-heading,
.preview-caption,
.lod-card-title {
  justify-content: space-between;
}

.asset-summary-heading {
  align-items: flex-start;
  gap: var(--spacing-card);
}

.asset-summary-heading h2,
.section-heading h3,
.section-heading p,
.eyebrow,
.legacy-note {
  margin: 0;
}

.asset-summary-heading h2 {
  margin-top: calc(var(--spacing-card) / 4);
  color: var(--color-text-heading);
  font-size: var(--font-size-heading);
}

.eyebrow {
  color: var(--color-text-secondary);
  font-size: var(--font-size-caption);
}

.summary-actions,
.delivery-readiness,
.preview-selector,
.review-actions,
.lod-card-title {
  gap: calc(var(--spacing-card) / 2);
}

.summary-actions,
.delivery-readiness,
.preview-selector {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
}

.summary-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: var(--spacing-card);
  margin-top: var(--spacing-card);
  padding-top: var(--spacing-card);
  border-top: 1px solid var(--color-border);
}

.summary-grid > div,
.source-details > div,
.artifact-expand > div {
  display: grid;
  gap: calc(var(--spacing-card) / 4);
  min-width: 0;
}

.label {
  color: var(--color-text-secondary);
  font-size: var(--font-size-caption);
}

.section-heading {
  gap: var(--spacing-card);
  margin-bottom: var(--spacing-card);
}

.section-heading > div {
  display: grid;
  gap: calc(var(--spacing-card) / 4);
}

.review-workspace {
  display: grid;
  grid-template-columns: minmax(0, 2fr) minmax(320px, 0.85fr);
  align-items: start;
  gap: var(--spacing-section);
}

.preview-alert,
.preview-selector,
.preview-stage,
.preview-caption,
.delivery-readiness,
.audit-checklist {
  margin-bottom: var(--spacing-card);
}

.preview-option {
  display: grid;
  gap: calc(var(--spacing-card) / 4);
  padding: calc(var(--spacing-card) / 2) var(--spacing-card);
  color: var(--color-text-secondary);
  text-align: left;
  background: var(--color-bg-base);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-button);
  cursor: pointer;
}

.preview-option:hover,
.preview-option.active {
  color: var(--color-primary);
  border-color: var(--color-primary);
}

.preview-option.active {
  background: var(--color-primary-light);
}

.preview-option small {
  color: var(--color-text-muted);
  font-size: var(--font-size-badge);
}

.preview-stage {
  display: grid;
  min-height: 460px;
}

.asset-image-preview {
  width: 100%;
  height: 460px;
  background-color: var(--color-bg-base);
  background-image:
    linear-gradient(45deg, var(--color-bg-subtle) 25%, transparent 25%),
    linear-gradient(-45deg, var(--color-bg-subtle) 25%, transparent 25%),
    linear-gradient(45deg, transparent 75%, var(--color-bg-subtle) 75%),
    linear-gradient(-45deg, transparent 75%, var(--color-bg-subtle) 75%);
  background-position: 0 0, 0 12px, 12px -12px, -12px 0;
  background-size: 24px 24px;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-card);
}

.preview-stage :deep(.el-empty) {
  min-height: 460px;
  background: var(--color-bg-page);
  border: 1px dashed var(--color-border-strong);
  border-radius: var(--radius-card);
}

.preview-caption > div {
  display: grid;
  gap: calc(var(--spacing-card) / 4);
}

.review-panel {
  position: sticky;
  top: var(--spacing-card);
}

.audit-checklist {
  display: grid;
  gap: 0;
  padding: 0;
  list-style: none;
  border-top: 1px solid var(--color-border);
}

.audit-checklist li {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--spacing-card);
  padding: var(--spacing-card) 0;
  border-bottom: 1px solid var(--color-border);
}

.audit-checklist li > div {
  display: grid;
  gap: calc(var(--spacing-card) / 4);
}

.audit-checklist li span:not(.status-tag) {
  color: var(--color-text-secondary);
  font-size: var(--font-size-caption);
  line-height: 1.5;
}

.review-actions {
  display: grid;
  grid-template-columns: 1fr 1fr;
}

.review-actions :deep(.el-button) {
  margin-left: 0;
}

.technical-collapse {
  border-top: 1px solid var(--color-border);
}

.collapse-title {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--spacing-card);
  width: 100%;
  padding-right: var(--spacing-card);
}

.source-details {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: var(--spacing-card);
  padding: var(--spacing-card) 0;
}

.wide-field {
  grid-column: 1 / -1;
}

.artifact-expand {
  display: grid;
  gap: var(--spacing-card);
  padding: var(--spacing-card);
  background: var(--color-bg-page);
  border-radius: var(--radius-card);
}

.evidence-path {
  display: block;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.source-empty {
  display: grid;
  justify-items: center;
  gap: var(--spacing-card);
}

.source-upload {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto;
  align-items: center;
  gap: calc(var(--spacing-card) / 2);
  width: min(100%, 720px);
  padding: var(--spacing-card);
  background: var(--color-bg-page);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-card);
}

.file-input {
  min-width: 0;
  color: var(--color-text-primary);
  font-size: var(--font-size-body);
}

.field-hint {
  grid-column: 1 / -1;
  margin: 0;
  color: var(--color-text-muted);
  font-size: var(--font-size-caption);
  line-height: 1.5;
}

.source-file-feedback {
  grid-column: 1 / -1;
}

.lod-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: var(--spacing-card);
  margin-top: var(--spacing-card);
}

.lod-card {
  min-width: 0;
  padding: var(--spacing-card);
  background: var(--color-bg-page);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-card);
}

.lod-card-title {
  margin-bottom: calc(var(--spacing-card) / 2);
}

.lod-preview,
.lod-placeholder {
  width: 100%;
  height: 130px;
  background: var(--color-bg-subtle);
  border-radius: var(--radius-tag);
}

.lod-placeholder {
  display: grid;
  place-items: center;
  color: var(--color-text-secondary);
  font-size: var(--font-size-body);
}

@media (max-width: 1180px) {
  .review-workspace {
    grid-template-columns: 1fr;
  }

  .review-panel {
    position: static;
  }
}

@media (max-width: 900px) {
  .summary-grid,
  .source-details,
  .lod-grid {
    grid-template-columns: 1fr;
  }

  .wide-field {
    grid-column: auto;
  }

  .asset-summary-heading {
    flex-direction: column;
  }
}
</style>
