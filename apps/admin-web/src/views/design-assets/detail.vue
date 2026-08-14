<template>
  <section class="ops-page" v-loading="loading">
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
      <section class="content-panel page-heading">
        <div>
          <p class="eyebrow">{{ asset.code }} · {{ asset.semantic_category }}</p>
          <h2>{{ asset.name }}</h2>
          <p class="muted">
            工作版本 {{ asset.working_content_version || "—" }} · {{ statusLabel(asset.status) }}
          </p>
        </div>
        <div class="heading-actions">
          <el-button @click="router.push('/admin/design-assets')">返回列表</el-button>
          <span v-if="asset.status === 'draft'" class="muted">
            自动派生和质量审核完成后才能发布
          </span>
        </div>
      </section>

      <section class="content-panel">
        <div class="section-heading">
          <h3>基础信息</h3>
          <span class="muted">生产 COS / 本地 S3 兼容对象存储</span>
        </div>
        <div class="info-grid">
          <div>
            <span class="label">生命周期</span>
            <strong>{{ statusLabel(asset.status) }}</strong>
          </div>
          <div>
            <span class="label">质量审核</span>
            <strong>{{ qualityLabel(asset.quality_status) }}</strong>
          </div>
          <div>
            <span class="label">源模型</span>
            <strong>{{ asset.source_ready ? "已入库" : "待上传" }}</strong>
          </div>
          <div>
            <span class="label">自动派生</span>
            <strong>{{ derivationStatusLabel(asset.derivation_status) }}</strong>
          </div>
        </div>
      </section>

      <section v-if="asset.version" class="content-panel">
        <div class="section-heading">
          <div>
            <h3>源模型</h3>
            <p class="muted">源文件不可变；替换模型时需要创建新的内容版本。</p>
          </div>
          <span :class="['status-tag', asset.source_ready ? 'success' : 'closed']">
            {{ asset.source_ready ? "已入库" : "待上传" }}
          </span>
        </div>

        <div v-if="asset.version.source" class="source-details">
          <div>
            <span class="label">文件名</span>
            <strong>{{ asset.version.source.file_name }}</strong>
          </div>
          <div>
            <span class="label">格式与大小</span>
            <strong>
              {{ asset.version.source.format.toUpperCase() }} ·
              {{ formatSize(asset.version.source.byte_size) }}
            </strong>
          </div>
          <div class="wide-field">
            <span class="label">SHA-256</span>
            <code class="code-text">{{ asset.version.source.content_hash }}</code>
          </div>
          <div class="wide-field">
            <span class="label">私有对象键</span>
            <code class="code-text">{{ asset.version.source.object_path }}</code>
          </div>
        </div>

        <div v-else class="source-empty">
          <el-empty description="当前版本尚未上传源模型" :image-size="80" />
          <div v-if="canWrite && asset.status === 'draft'" class="source-upload">
            <input
              :key="sourceInputKey"
              class="file-input"
              type="file"
              accept=".fbx,.zip,application/zip,application/octet-stream"
              @change="selectSourceFile"
            />
            <el-button
              type="primary"
              :loading="uploadingSource"
              :disabled="!sourceFile"
              @click="uploadSource"
            >
              {{ sourceUploadStage || "上传源模型" }}
            </el-button>
            <p class="field-hint">
              支持单个 FBX，或仅含一个 FBX 与本地贴图的 ZIP，最大 200 MiB。
            </p>
          </div>
        </div>
      </section>

      <section v-if="asset.version" class="content-panel">
        <div class="section-heading">
          <div>
            <h3>自动派生任务</h3>
            <p class="muted">
              系统将源模型转换为 2D、小程序双 LOD 预览、标准模型和 AI 控制证据。
            </p>
          </div>
          <span :class="['status-tag', derivationStatusClass(asset.derivation_status)]">
            {{ derivationStatusLabel(asset.derivation_status) }}
          </span>
        </div>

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
        <el-empty v-else description="上传源模型后会自动创建派生任务" :image-size="80" />
      </section>

      <section v-if="asset.version?.artifacts.length" class="content-panel">
        <div class="section-heading">
          <div>
            <h3>派生产物证据</h3>
            <p class="muted">产物已由服务端复核并自动上传至私有 COS，不接受外部手工替换。</p>
          </div>
        </div>
        <el-table :data="asset.version.artifacts" class="data-table" size="small">
          <el-table-column label="用途" min-width="170">
            <template #default="{ row }">
              <div class="stack-cell">
                <strong>{{ artifactPurposeLabel(row.purpose) }}</strong>
                <code class="code-text">{{ row.purpose }} · {{ row.variant }}</code>
              </div>
            </template>
          </el-table-column>
          <el-table-column label="格式与大小" width="140">
            <template #default="{ row }">
              {{ row.format.toUpperCase() }} · {{ formatSize(row.byte_size) }}
            </template>
          </el-table-column>
          <el-table-column label="质量指标" min-width="230">
            <template #default="{ row }">{{ artifactMetricLabel(row) }}</template>
          </el-table-column>
          <el-table-column label="检查" width="100">
            <template #default="{ row }">
              <span :class="['status-tag', row.quality_status === 'passed' ? 'success' : 'failed']">
                {{ qualityLabel(row.quality_status) }}
              </span>
            </template>
          </el-table-column>
          <el-table-column label="私有对象键" min-width="280">
            <template #default="{ row }">
              <code class="code-text evidence-path">{{ row.object_path }}</code>
            </template>
          </el-table-column>
        </el-table>
      </section>

      <section v-if="asset.version?.validation_reports.length" class="content-panel">
        <div class="section-heading">
          <div>
            <h3>自动检查报告</h3>
            <p class="muted">报告哈希、配置版本和指标用于审核与故障追踪。</p>
          </div>
        </div>
        <el-table :data="asset.version.validation_reports" class="data-table" size="small">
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
          <el-table-column label="关键指标" min-width="260">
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
      </section>

      <section class="content-panel">
        <div class="section-heading">
          <div>
            <h3>交付就绪状态</h3>
            <p class="muted">目录、小程序和 AI 能力独立判定，避免由单个“渲染模型”混合表达。</p>
          </div>
        </div>
        <div class="readiness-grid">
          <div class="readiness-card">
            <span class="label">资产目录</span>
            <strong>{{ asset.catalog_ready ? "已就绪" : "待派生" }}</strong>
            <p class="muted">源模型、标准模型、尺寸与坐标血缘</p>
          </div>
          <div class="readiness-card">
            <span class="label">微信小程序</span>
            <strong>{{ asset.mobile_ready ? "已就绪" : "待派生" }}</strong>
            <p class="muted">2D 平面图、preview_lod1、preview_lod2</p>
          </div>
          <div class="readiness-card">
            <span class="label">AI 渲染辅助</span>
            <strong>{{ asset.ai_ready ? "已就绪" : "待派生" }}</strong>
            <p class="muted">ai_control 与 appearance_ref</p>
          </div>
        </div>
      </section>

      <section v-if="asset.version?.lods.length" class="content-panel">
        <div class="section-heading">
          <div>
            <h3>历史交付文件</h3>
            <p class="muted">旧版 2D / preview / render 文件仅供兼容查看，不再作为新建入口。</p>
          </div>
        </div>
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
            <code class="code-text lod-path">{{ lod.object_path || "—" }}</code>
          </div>
        </div>
      </section>

      <section v-if="asset.version" class="content-panel">
        <div class="section-heading">
          <h3>质量审核</h3>
          <span class="muted">移动交付产物完成自动检查后才可人工审核</span>
        </div>
        <div class="review-row">
          <div>
            <strong>整体质量</strong>
            <span>{{ qualityLabel(asset.version.quality_status) }}</span>
          </div>
          <template v-if="asset.status === 'draft' && canReview && asset.mobile_ready">
            <el-button size="small" type="success" @click="review('passed')">
              通过质量
            </el-button>
            <el-button size="small" type="danger" plain @click="review('failed')">
              质量不通过
            </el-button>
          </template>
          <span v-else-if="asset.status !== 'draft'" class="muted">当前版本已结束草稿审核</span>
          <span v-else-if="!asset.mobile_ready" class="muted">等待小程序交付产物就绪</span>
          <span v-else class="muted">当前账号无质量审核权限</span>
        </div>
      </section>
    </template>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import { useRoute, useRouter } from "vue-router";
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

const MAX_SOURCE_BYTES = 200 * 1024 * 1024;
const route = useRoute();
const router = useRouter();
const identity = useIdentityStore();
const asset = ref<DesignAsset | null>(null);
const loading = ref(false);
const uploadingSource = ref(false);
const retryingJobId = ref("");
const errorMessage = ref("");
const successMessage = ref("");
const sourceUploadWarning = ref("");
const sourceUploadStage = ref("");
const sourceFile = ref<File | null>(null);
const sourceInputKey = ref(0);

const canWrite = computed(() => identity.hasPermission("design_asset:write"));
const canReview = computed(() => identity.hasPermission("design_asset:review"));

function statusLabel(status: string) {
  return ({
    draft: "草稿",
    active: "已发布",
    retired: "已退役",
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

function derivationStatusLabel(status: string) {
  return ({
    not_started: "未开始",
    queued: "已排队",
    inspecting: "检查源文件",
    normalizing: "标准化",
    deriving: "生成产物",
    validating: "自动检查",
    awaiting_review: "待审核",
    succeeded: "已完成",
    processing: "处理中",
    failed: "失败",
  } as Record<string, string>)[status] || status;
}

function derivationStatusClass(status: string) {
  if (status === "succeeded") return "success";
  if (status === "failed") return "failed";
  if (status === "not_started") return "closed";
  if (status === "awaiting_review") return "pending";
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
    awaiting_review: "等待人工审核",
    completed: "已完成",
    failed: "失败",
  } as Record<string, string>)[stage] || stage;
}

function jobResultLabel(status: string) {
  if (status === "queued") return "任务已登记，将由后续转换 Worker 消费";
  if (status === "awaiting_review" || status === "succeeded") return "派生产物已生成并登记";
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

function artifactMetricLabel(artifact: DesignAssetArtifact) {
  const metrics: string[] = [];
  if (artifact.triangle_count != null) metrics.push(`${artifact.triangle_count} 三角面`);
  if (artifact.draw_call_count != null) metrics.push(`${artifact.draw_call_count} Draw Call`);
  if (artifact.max_texture_edge_px != null) {
    metrics.push(`贴图最长边 ${artifact.max_texture_edge_px}px`);
  }
  if (artifact.max_image_edge_px != null) {
    metrics.push(`图片最长边 ${artifact.max_image_edge_px}px`);
  }
  return metrics.join(" · ") || "—";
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

function formatDateTime(value: string) {
  return value ? value.replace("T", " ").replace("Z", "").slice(0, 16) : "—";
}

function sourceMimeType(file: File) {
  return file.name.toLowerCase().endsWith(".zip") ? "application/zip" : "application/octet-stream";
}

function createIdempotencyKey() {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
    return `source-${crypto.randomUUID()}`;
  }
  return `source-${Date.now()}-${Math.random().toString(36).slice(2)}`;
}

function selectSourceFile(event: Event) {
  sourceFile.value = (event.target as HTMLInputElement).files?.[0] || null;
  errorMessage.value = "";
}

function validateSourceFile(file: File) {
  const name = file.name.toLowerCase();
  if (!name.endsWith(".fbx") && !name.endsWith(".zip")) {
    throw new Error("源模型只支持 FBX 或 ZIP 格式");
  }
  if (file.size <= 0 || file.size > MAX_SOURCE_BYTES) {
    throw new Error("源模型必须大于 0 且不超过 200 MiB");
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
    validateSourceFile(file);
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
    sourceInputKey.value += 1;
    sourceUploadWarning.value = "";
    errorMessage.value = "";
    await router.replace({ path: route.path });
  } catch (error) {
    errorMessage.value = getErrorMessage(error, "源模型上传失败，请检查文件后重试");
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

async function review(decision: "passed" | "failed") {
  if (!asset.value?.version || !canReview.value || !asset.value.mobile_ready) return;
  loading.value = true;
  try {
    asset.value = await reviewDesignAsset(asset.value.id, asset.value.version.id, { decision });
  } catch (error) {
    errorMessage.value = getErrorMessage(error, "审核提交失败");
  } finally {
    loading.value = false;
  }
}

onMounted(() => {
  if (route.query.sourceUpload === "failed") {
    sourceUploadWarning.value = "资产草稿已创建，但源模型上传未完成，请在本页重新选择文件上传。";
  }
  void load();
});
</script>

<style scoped>
.page-heading,
.section-heading,
.heading-actions,
.review-row,
.lod-card-title {
  display: flex;
  align-items: center;
}

.page-heading,
.section-heading,
.lod-card-title {
  justify-content: space-between;
}

.page-heading {
  align-items: flex-start;
}

.page-heading h2,
.section-heading h3,
.section-heading p,
.eyebrow {
  margin: 0;
}

.heading-actions,
.review-row,
.lod-card-title {
  gap: 10px;
}

.section-heading {
  gap: var(--spacing-card);
  margin-bottom: var(--spacing-card);
}

.section-heading > div {
  display: grid;
  gap: 4px;
}

.info-grid,
.source-details,
.readiness-grid,
.lod-grid {
  display: grid;
  gap: var(--spacing-card);
}

.info-grid {
  grid-template-columns: repeat(4, minmax(0, 1fr));
}

.source-details {
  grid-template-columns: repeat(2, minmax(0, 1fr));
}

.info-grid > div,
.source-details > div,
.readiness-card {
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.wide-field {
  grid-column: 1 / -1;
}

.label {
  color: var(--color-text-secondary);
  font-size: var(--font-size-caption);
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
  gap: 10px;
  width: min(100%, 680px);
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

.readiness-grid,
.lod-grid {
  grid-template-columns: repeat(3, minmax(0, 1fr));
}

.readiness-card,
.lod-card {
  padding: var(--spacing-card);
  background: var(--color-bg-page);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-card);
}

.readiness-card p {
  margin: 0;
  font-size: var(--font-size-caption);
  line-height: 1.5;
}

.lod-card {
  min-width: 0;
}

.lod-card-title {
  margin-bottom: 10px;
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

.lod-path {
  display: block;
  overflow: hidden;
  margin-top: 10px;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.evidence-path {
  display: block;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.review-row {
  padding: 12px 0;
  border-bottom: 1px solid var(--color-bg-subtle);
}

.review-row > div {
  display: flex;
  flex: 1;
  gap: 8px;
}

@media (max-width: 900px) {
  .info-grid,
  .source-details,
  .readiness-grid,
  .lod-grid {
    grid-template-columns: 1fr;
  }

  .wide-field {
    grid-column: auto;
  }

  .page-heading {
    flex-direction: column;
    gap: 12px;
  }
}
</style>
