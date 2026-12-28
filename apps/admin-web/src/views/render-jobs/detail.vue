<template>
  <section class="ops-page">
    <el-alert
      v-if="errorMessage"
      :title="errorMessage"
      type="warning"
      show-icon
      :closable="false"
      class="detail-alert"
    />

    <div v-loading="loading" class="detail-stack">
      <div class="content-panel">
        <div class="panel-heading">
          <div>
            <div class="panel-title">渲染任务详情</div>
          </div>
          <el-tag v-if="job" :type="statusTagType(job.status)" effect="plain">
            {{ statusLabel(job.status) }}
          </el-tag>
        </div>

        <el-descriptions v-if="job" :column="3" border>
          <el-descriptions-item label="任务 ID">
            <span class="code-text">{{ job.id }}</span>
          </el-descriptions-item>
          <el-descriptions-item label="用户 ID">
            <span class="code-text">{{ job.user_id }}</span>
          </el-descriptions-item>
          <el-descriptions-item label="版本">
            v{{ job.version ?? 1 }}
            <span v-if="job.parent_job_id" class="muted">（微调自 {{ job.parent_job_id.slice(0, 8) }}）</span>
          </el-descriptions-item>
          <el-descriptions-item label="空间">
            {{ job.room_label || job.room_type || job.scenes?.[0]?.room_type || "未标注" }}
          </el-descriptions-item>
          <el-descriptions-item label="结构快照 ID">
            <span class="code-text">{{ job.structure_snapshot?.id || "无" }}</span>
          </el-descriptions-item>
          <el-descriptions-item label="设计风格">
            {{ job.style_template?.name || "未关联" }}
          </el-descriptions-item>
          <el-descriptions-item label="调用模型">
            {{ job.input_profile?.model_name || "默认模型" }}
          </el-descriptions-item>
          <el-descriptions-item label="创建时间">
            {{ formatDateTime(job.created_at) }}
          </el-descriptions-item>
          <el-descriptions-item label="更新时间">
            {{ formatDateTime(job.updated_at) }}
          </el-descriptions-item>
          <el-descriptions-item label="失败原因">
            {{ job.failure_summary || "无" }}
          </el-descriptions-item>
          <el-descriptions-item v-if="job.user_prompt" label="用户要求" :span="3">
            {{ job.user_prompt }}
          </el-descriptions-item>
          <el-descriptions-item v-if="job.clay_categories?.length" label="素模家具清单" :span="3">
            {{ job.clay_categories.join("、") }}
          </el-descriptions-item>
        </el-descriptions>
        <el-empty v-else description="暂无任务详情" />
      </div>

      <div v-if="job" class="content-panel">
        <div class="panel-title" style="margin-bottom: 14px">画面对照（4:3）</div>
        <div class="image-compare-grid">
          <div class="image-card">
            <div class="image-card-title">3D 透视底图</div>
            <el-image
              v-if="job.base_image_url"
              :src="job.base_image_url"
              :preview-src-list="previewList"
              fit="cover"
              class="preview-frame"
            />
            <div v-else class="preview-empty">无底图</div>
          </div>

          <div class="image-card">
            <div class="image-card-title">风格参考图</div>
            <el-image
              v-if="job.style_reference_image_url"
              :src="job.style_reference_image_url"
              :preview-src-list="previewList"
              fit="cover"
              class="preview-frame"
            />
            <div v-else class="preview-empty">未附带风格图</div>
          </div>

          <div class="image-card">
            <div class="image-card-title">AI 效果图成果</div>
            <el-image
              v-if="resultImageUrl"
              :src="resultImageUrl"
              :preview-src-list="previewList"
              fit="cover"
              class="preview-frame"
            />
            <div v-else class="preview-empty">暂无成品图</div>
          </div>
        </div>
      </div>

      <div v-if="job" class="content-panel">
        <div class="panel-heading">
          <div class="panel-title">调用与账单留痕</div>
          <el-tag type="info" effect="plain">{{ attempts.length }} 次调用</el-tag>
        </div>
        <el-table :data="attempts" stripe empty-text="暂无调用记录">
          <el-table-column prop="attempt_no" label="序号" width="70" />
          <el-table-column prop="status" label="状态" width="120" />
          <el-table-column prop="model_name" label="模型" min-width="150" />
          <el-table-column label="耗时" width="110">
            <template #default="{ row }">
              {{ row.duration_ms != null ? `${(row.duration_ms / 1000).toFixed(1)}s` : "-" }}
            </template>
          </el-table-column>
          <el-table-column prop="provider_request_id" label="供应商请求 ID" min-width="180" />
          <el-table-column prop="error_code" label="错误码" width="140">
            <template #default="{ row }">{{ row.error_code || "-" }}</template>
          </el-table-column>
        </el-table>

        <div v-if="latestPrompt" class="prompt-box">
          <div class="prompt-label">最终提示词</div>
          <pre class="prompt-text">{{ latestPrompt }}</pre>
        </div>
      </div>
    </div>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref, watch } from "vue";
import { useRoute } from "vue-router";

import { getAdminRenderJob, getErrorMessage, type AdminRenderJobDetail } from "../../api/client";

const route = useRoute();
const loading = ref(false);
const errorMessage = ref("");
const job = ref<AdminRenderJobDetail | null>(null);

const resultImageUrl = computed(
  () => job.value?.result_image_url || job.value?.scenes?.[0]?.assets?.[0]?.image_url || null,
);

const previewList = computed(() =>
  [job.value?.base_image_url, job.value?.style_reference_image_url, resultImageUrl.value].filter(
    (url): url is string => Boolean(url),
  ),
);

const attempts = computed(() =>
  (job.value?.execution_details ?? []).flatMap((detail) => detail.attempts ?? []),
);

const latestPrompt = computed(
  () => attempts.value.find((item) => item.prompt)?.prompt || "",
);

function statusLabel(status: string): string {
  const map: Record<string, string> = {
    QUEUED: "排队中",
    RENDERING: "生成中",
    SUCCEEDED: "已完成",
    FAILED: "已失败",
    EXPIRED: "已超时",
  };
  return map[status] ?? status;
}

function statusTagType(status: string): "success" | "danger" | "warning" | "info" {
  if (status === "SUCCEEDED") return "success";
  if (status === "FAILED" || status === "EXPIRED") return "danger";
  if (status === "RENDERING") return "warning";
  return "info";
}

function formatDateTime(value?: string | null): string {
  if (!value) return "-";
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? value : date.toLocaleString("zh-CN", { hour12: false });
}

async function load() {
  const id = String(route.params.id ?? "");
  if (!id) return;
  loading.value = true;
  errorMessage.value = "";
  try {
    job.value = await getAdminRenderJob(id);
  } catch (error) {
    errorMessage.value = getErrorMessage(error);
  } finally {
    loading.value = false;
  }
}

onMounted(load);
watch(() => route.params.id, load);
</script>

<style scoped>
.detail-stack {
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.image-compare-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(240px, 1fr));
  gap: 16px;
}

.image-card {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.image-card-title {
  font-size: 13px;
  font-weight: 600;
  color: var(--color-text-secondary);
}

.preview-frame {
  width: 100%;
  aspect-ratio: 4 / 3;
  border-radius: 8px;
  background: var(--color-bg-subtle);
}

.preview-empty {
  display: grid;
  place-items: center;
  width: 100%;
  aspect-ratio: 4 / 3;
  border-radius: 8px;
  border: 1px dashed var(--color-border-base);
  color: var(--color-text-muted);
  font-size: 13px;
}

.prompt-box {
  margin-top: 16px;
  padding: 12px 14px;
  border-radius: 8px;
  background: var(--color-bg-subtle);
}

.prompt-label {
  font-size: 12px;
  font-weight: 600;
  color: var(--color-text-secondary);
  margin-bottom: 6px;
}

.prompt-text {
  margin: 0;
  white-space: pre-wrap;
  word-break: break-word;
  font-size: 13px;
  line-height: 1.6;
  font-family: inherit;
}
</style>
