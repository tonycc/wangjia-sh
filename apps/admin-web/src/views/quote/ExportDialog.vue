<script setup lang="ts">
import { ref, watch, onBeforeUnmount } from "vue";
import { useQuoteStore } from "../../stores/quote";
import { getErrorMessage } from "../../api/client";
import type { ExportStatusResponse } from "../../api/quote";

const props = defineProps<{
  visible: boolean;
  quoteId: string;
}>();

const emit = defineEmits<{
  (e: "update:visible", v: boolean): void;
}>();

const store = useQuoteStore();

const selectedFormat = ref<"excel" | "pdf">("excel");
const selectedTemplate = ref<"detailed" | "summary" | "simple">("detailed");

const submitting = ref(false);
const submitError = ref("");

// Export job tracking
const currentJob = ref<ExportStatusResponse | null>(null);
const polling = ref(false);
let pollTimer: ReturnType<typeof setInterval> | null = null;
let pollCount = 0;
const MAX_POLLS = 30;

function handleClose() {
  stopPolling();
  emit("update:visible", false);
}

function stopPolling() {
  if (pollTimer) {
    clearInterval(pollTimer);
    pollTimer = null;
  }
  polling.value = false;
}

async function handleSubmit() {
  submitting.value = true;
  submitError.value = "";
  try {
    const job = await store.requestExport(
      props.quoteId,
      selectedFormat.value,
      selectedTemplate.value,
    );
    currentJob.value = job;
    startPolling(job.id);
  } catch (err) {
    submitError.value = getErrorMessage(err);
  } finally {
    submitting.value = false;
  }
}

function startPolling(exportId: string) {
  pollCount = 0;
  polling.value = true;

  // Immediate first poll
  doPoll();

  pollTimer = setInterval(() => {
    if (pollCount >= MAX_POLLS) {
      stopPolling();
      return;
    }
    doPoll();
  }, 2000);
}

async function doPoll() {
  if (!currentJob.value) return;
  pollCount++;
  try {
    const updated = await store.pollExportStatus(props.quoteId, currentJob.value.id);
    currentJob.value = updated;
    if (updated.status === "completed" || updated.status === "failed") {
      stopPolling();
    }
  } catch {
    // polling errors are non-fatal, will retry
  }
}

function statusLabel(status: string): string {
  switch (status) {
    case "pending": return "等待中";
    case "processing": return "处理中";
    case "completed": return "已完成";
    case "failed": return "失败";
    default: return status;
  }
}

function statusTagType(status: string): "info" | "warning" | "success" | "danger" {
  switch (status) {
    case "pending": return "info";
    case "processing": return "warning";
    case "completed": return "success";
    case "failed": return "danger";
    default: return "info";
  }
}

function handleDownload() {
  if (currentJob.value?.file_url) {
    window.open(currentJob.value.file_url, "_blank");
  }
}

watch(
  () => props.visible,
  (v) => {
    if (!v) {
      stopPolling();
      currentJob.value = null;
      submitError.value = "";
      pollCount = 0;
    }
  },
);

onBeforeUnmount(() => {
  stopPolling();
});
</script>

<template>
  <el-dialog
    :model-value="visible"
    @update:model-value="emit('update:visible', $event)"
    title="导出报价单"
    width="500px"
    :close-on-click-modal="false"
  >
    <div v-loading="submitting || polling">
      <el-alert
        v-if="submitError"
        :title="submitError"
        type="error"
        show-icon
        class="mb-16"
        @close="submitError = ''"
      />

      <!-- Form (shown before submit) -->
      <template v-if="!currentJob">
        <el-form label-position="top">
          <el-form-item label="导出格式">
            <el-radio-group v-model="selectedFormat">
              <el-radio value="excel">Excel</el-radio>
              <el-radio value="pdf">PDF</el-radio>
            </el-radio-group>
          </el-form-item>

          <el-form-item label="导出模板">
            <el-radio-group v-model="selectedTemplate">
              <el-radio value="detailed">详细报价单</el-radio>
              <el-radio value="summary">汇总报价单</el-radio>
              <el-radio value="simple">简版报价单</el-radio>
            </el-radio-group>
          </el-form-item>
        </el-form>
      </template>

      <!-- Export status (shown after submit) -->
      <div v-if="currentJob" class="export-status">
        <div class="status-row">
          <span class="status-label">导出状态</span>
          <el-tag :type="statusTagType(currentJob.status)">
            {{ statusLabel(currentJob.status) }}
          </el-tag>
        </div>

        <div v-if="currentJob.status === 'completed'" class="download-section mt-16">
          <el-button type="primary" @click="handleDownload">
            下载文件
          </el-button>
        </div>

        <el-alert
          v-if="currentJob.status === 'failed' && currentJob.error_message"
          :title="currentJob.error_message"
          type="error"
          show-icon
          class="mt-16"
        />
      </div>
    </div>

    <template #footer>
      <el-button @click="handleClose">取消</el-button>
      <el-button
        v-if="!currentJob"
        type="primary"
        :loading="submitting"
        @click="handleSubmit"
      >
        开始导出
      </el-button>
      <el-button
        v-if="currentJob && currentJob.status === 'completed'"
        type="primary"
        @click="handleClose"
      >
        关闭
      </el-button>
    </template>
  </el-dialog>
</template>

<style scoped>
.export-status {
  padding: 4px 0;
}
.status-row {
  display: flex;
  align-items: center;
  gap: 12px;
}
.status-label {
  font-size: 14px;
  color: #202722;
}
.download-section {
  text-align: center;
}
.mt-16 {
  margin-top: 16px;
}
.mb-16 {
  margin-bottom: 16px;
}
</style>
