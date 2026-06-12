<template>
  <section class="ops-page">
    <div class="ops-toolbar">
      <div>
        <h1 class="page-title">任务排查</h1>
        <div class="page-subtitle">查看任务、户型、风格、场景、资产、失败原因和外部请求摘要。</div>
      </div>
      <el-button @click="goBack">返回列表</el-button>
    </div>

    <el-alert v-if="errorMessage" :title="errorMessage" type="warning" show-icon :closable="false" class="detail-alert" />

    <div v-if="job" class="detail-grid">
      <div class="content-panel">
        <div class="panel-title">基础信息</div>
        <el-descriptions :column="1" border>
          <el-descriptions-item label="任务 ID">
            <span class="code-text">{{ job.id }}</span>
          </el-descriptions-item>
          <el-descriptions-item label="用户 ID">
            <span class="sensitive-text">{{ job.user_id }}</span>
          </el-descriptions-item>
          <el-descriptions-item label="状态">
            <el-tag :type="getStatusType(job.status)" effect="plain">{{ getStatusText(job.status) }}</el-tag>
          </el-descriptions-item>
          <el-descriptions-item label="完成 / 失败">
            {{ job.completed_scene_count }} / {{ job.failed_scene_count }}
          </el-descriptions-item>
          <el-descriptions-item label="创建时间">{{ formatDateTime(job.created_at) }}</el-descriptions-item>
          <el-descriptions-item label="更新时间">{{ formatDateTime(job.updated_at) }}</el-descriptions-item>
          <el-descriptions-item label="耗时">{{ formatDuration(job.created_at, job.updated_at) }}</el-descriptions-item>
          <el-descriptions-item label="失败摘要">{{ job.failure_summary || "无" }}</el-descriptions-item>
        </el-descriptions>
      </div>

      <div class="content-panel">
        <div class="panel-title">户型与风格</div>
        <el-descriptions :column="1" border>
          <el-descriptions-item label="户型">
            {{ job.floor_plan_snapshot?.community_name ?? "未返回" }} · {{ job.floor_plan_snapshot?.name ?? "未返回" }}
          </el-descriptions-item>
          <el-descriptions-item label="面积">
            {{ job.floor_plan_snapshot?.area_square_meters ?? "-" }}㎡
          </el-descriptions-item>
          <el-descriptions-item label="房间">
            {{ job.floor_plan_snapshot?.room_summary ?? "未返回" }}
          </el-descriptions-item>
          <el-descriptions-item label="结构摘要">
            房间 {{ job.structure_snapshot?.rooms?.length ?? 0 }} / 墙体 {{ job.structure_snapshot?.walls?.length ?? 0 }} / 门窗 {{ job.structure_snapshot?.openings?.length ?? 0 }}
          </el-descriptions-item>
          <el-descriptions-item label="风格">{{ job.style_template?.name ?? "未返回" }}</el-descriptions-item>
        </el-descriptions>
      </div>
    </div>

    <div class="content-panel">
      <div class="panel-heading">
        <div class="panel-title">状态时间线</div>
        <el-tag effect="plain" type="info">由任务与场景状态派生</el-tag>
      </div>
      <div v-if="timelineItems.length > 0" class="timeline-list">
        <div v-for="item in timelineItems" :key="item.id" class="timeline-item">
          <div class="timeline-marker" />
          <div class="timeline-content">
            <strong>{{ item.title }}</strong>
            <span>{{ item.time }}</span>
            <small>{{ item.description }}</small>
          </div>
        </div>
      </div>
      <div v-else class="muted">未返回</div>
    </div>

    <div class="content-panel">
      <div class="panel-heading">
        <div class="panel-title">中间产物入口</div>
        <el-tag effect="plain" type="info">原始快照链接</el-tag>
      </div>
      <el-descriptions :column="1" border>
        <el-descriptions-item label="结构快照">
          <el-link
            v-if="job?.structure_snapshot?.raw_snapshot_url"
            :href="job.structure_snapshot.raw_snapshot_url"
            target="_blank"
            type="primary"
            :underline="false"
          >
            查看结构快照
          </el-link>
          <span v-else class="muted">未返回</span>
        </el-descriptions-item>
        <el-descriptions-item label="户型快照">
          <el-link
            v-if="job?.floor_plan_snapshot?.raw_snapshot_url"
            :href="job.floor_plan_snapshot.raw_snapshot_url"
            target="_blank"
            type="primary"
            :underline="false"
          >
            查看户型快照
          </el-link>
          <span v-else class="muted">未返回</span>
        </el-descriptions-item>
      </el-descriptions>
    </div>

    <div class="content-panel">
      <div class="panel-heading">
        <div class="panel-title">户型结构预览</div>
        <el-tag effect="plain" type="info">结构数据摘要</el-tag>
      </div>
      <StructurePreview :structure="job?.structure_snapshot ?? null" />
    </div>

    <div class="content-panel">
      <div class="panel-heading">
        <div class="panel-title">重试失败场景</div>
        <div class="danger-note">操作边界: 只有失败场景展示重试按钮，成功场景不允许重复入队。</div>
      </div>
      <el-table :data="job?.scenes ?? []" empty-text="暂无场景" stripe class="data-table">
        <el-table-column prop="room_type" label="房间" width="140" />
        <el-table-column label="状态" width="120">
          <template #default="{ row }">
            <el-tag :type="getSceneStatusType(row.status)" effect="plain">{{ getSceneStatusText(row.status) }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="资产数" width="90">
          <template #default="{ row }">{{ row.assets?.length ?? 0 }}</template>
        </el-table-column>
        <el-table-column label="失败原因" min-width="220">
          <template #default="{ row }">{{ row.failure_reason || "无" }}</template>
        </el-table-column>
        <el-table-column label="操作" width="150">
          <template #default="{ row }">
            <el-button
              v-if="row.status === 'FAILED'"
              type="warning"
              size="small"
              :loading="retryingSceneId === row.id"
              @click="handleRetry(row.id)"
            >
              重试
            </el-button>
            <span v-else class="muted">不可重试</span>
          </template>
        </el-table-column>
      </el-table>
    </div>

    <div class="content-panel">
      <div class="panel-heading">
        <div class="panel-title">渲染结果预览</div>
        <el-tag effect="plain" type="info">外部请求只展示摘要</el-tag>
      </div>
      <div v-if="assets.length > 0" class="asset-preview-grid">
        <div v-for="asset in assets" :key="asset.id" class="asset-preview-item">
          <el-image
            v-if="isPreviewableImage(asset.image_url)"
            :src="asset.image_url"
            class="asset-preview-image"
            fit="cover"
            lazy
          />
          <div v-else class="asset-preview-placeholder">
            <span>图片预览不可用</span>
            <small>{{ getAssetUrlScheme(asset.image_url) }}</small>
          </div>
          <div class="asset-preview-meta">
            <span>{{ asset.width }} × {{ asset.height }}</span>
            <strong>{{ asset.provider_request_id || "无外部请求 ID" }}</strong>
          </div>
        </div>
      </div>
      <div v-else class="asset-empty muted">暂无可预览的渲染结果。</div>
      <div class="asset-table-title">资产明细</div>
      <el-table :data="assets" empty-text="暂无资产" stripe class="data-table">
        <el-table-column label="资产 ID" min-width="220">
          <template #default="{ row }">
            <span class="code-text">{{ row.id }}</span>
          </template>
        </el-table-column>
        <el-table-column label="尺寸" width="120">
          <template #default="{ row }">{{ row.width }} × {{ row.height }}</template>
        </el-table-column>
        <el-table-column label="图片地址" min-width="260">
          <template #default="{ row }">
            <span class="code-text">{{ row.image_url }}</span>
          </template>
        </el-table-column>
        <el-table-column label="外部请求" min-width="180">
          <template #default="{ row }">{{ row.provider_request_id || "无" }}</template>
        </el-table-column>
      </el-table>
    </div>
  </section>
</template>

<script setup lang="ts">
import { ElMessage } from "element-plus";
import { computed, onMounted, ref, watch } from "vue";
import { useRouter } from "vue-router";

import {
  getAdminRenderJob,
  getErrorMessage,
  retryRenderScene,
  type RenderAsset,
  type RenderJob,
  type RenderJobStatus,
  type RenderScene,
  type RenderSceneStatus,
} from "../../api/client";
import StructurePreview from "./structure-preview.vue";

const props = defineProps<{
  jobId: string;
}>();

const router = useRouter();
const job = ref<RenderJob | null>(null);
const errorMessage = ref("");
const retryingSceneId = ref("");
let currentRequestId = 0;

const assets = computed<RenderAsset[]>(() => (job.value?.scenes ?? []).flatMap((scene: RenderScene) => scene.assets ?? []));

const timelineItems = computed(() => {
  if (!job.value) {
    return [];
  }

  const items = [
    {
      description: "任务创建并进入渲染链路",
      id: "created",
      time: formatDateTime(job.value.created_at),
      title: "创建时间",
    },
    {
      description: `当前任务状态: ${getStatusText(job.value.status)}`,
      id: "updated",
      time: formatDateTime(job.value.updated_at),
      title: "更新时间",
    },
  ];

  for (const scene of job.value.scenes ?? []) {
    items.push({
      description: `${scene.room_type}: ${getSceneStatusText(scene.status)}`,
      id: scene.id,
      time: formatDateTime(job.value.updated_at),
      title: "场景状态",
    });
  }

  return items;
});

function getStatusText(status: RenderJobStatus): string {
  const textMap: Record<RenderJobStatus, string> = {
    CREATED: "已创建",
    EXPIRED: "已过期",
    FAILED: "失败",
    PARTIAL_READY: "部分成功",
    PLAN_RESOLVED: "户型已解析",
    QUEUED: "排队中",
    RENDERING: "生成中",
    STRUCTURE_READY: "结构就绪",
    SUCCEEDED: "成功",
  };
  return textMap[status];
}

function getStatusType(status: RenderJobStatus): "danger" | "info" | "primary" | "success" | "warning" {
  if (status === "SUCCEEDED") {
    return "success";
  }
  if (status === "FAILED" || status === "EXPIRED") {
    return "danger";
  }
  if (status === "PARTIAL_READY") {
    return "warning";
  }
  if (status === "QUEUED" || status === "RENDERING") {
    return "primary";
  }
  return "info";
}

function getSceneStatusText(status: RenderSceneStatus): string {
  const textMap: Record<RenderSceneStatus, string> = {
    FAILED: "失败",
    PENDING: "等待中",
    RENDERING: "生成中",
    SUCCEEDED: "成功",
  };
  return textMap[status];
}

function getSceneStatusType(status: RenderSceneStatus): "danger" | "info" | "primary" | "success" {
  if (status === "SUCCEEDED") {
    return "success";
  }
  if (status === "FAILED") {
    return "danger";
  }
  if (status === "RENDERING") {
    return "primary";
  }
  return "info";
}

function goBack(): void {
  void router.push("/supply/admin/render-jobs");
}

function isPreviewableImage(imageUrl: string): boolean {
  return /^(https?:\/\/|data:image\/|\/)/.test(imageUrl);
}

function getAssetUrlScheme(imageUrl: string): string {
  const [scheme] = imageUrl.split(":");
  return scheme && scheme !== imageUrl ? `${scheme}://` : "未返回 URL";
}

function formatDateTime(value: string | null | undefined): string {
  if (!value) {
    return "未返回";
  }

  const date = new Date(value);
  if (Number.isNaN(date.getTime())) {
    return "未返回";
  }

  return date.toLocaleString("zh-CN", { hour12: false });
}

function formatDuration(start: string | null | undefined, end: string | null | undefined): string {
  if (!start || !end) {
    return "未返回";
  }

  const startTime = new Date(start).getTime();
  const endTime = new Date(end).getTime();
  if (Number.isNaN(startTime) || Number.isNaN(endTime) || endTime < startTime) {
    return "未返回";
  }

  const totalSeconds = Math.floor((endTime - startTime) / 1000);
  if (totalSeconds < 60) {
    return `${totalSeconds} 秒`;
  }

  const minutes = Math.floor(totalSeconds / 60);
  const seconds = totalSeconds % 60;
  if (minutes < 60) {
    return `${minutes} 分 ${seconds} 秒`;
  }

  const hours = Math.floor(minutes / 60);
  return `${hours} 小时 ${minutes % 60} 分`;
}

async function loadJob(): Promise<void> {
  const requestId = currentRequestId + 1;
  currentRequestId = requestId;
  errorMessage.value = "";

  try {
    const nextJob = await getAdminRenderJob(props.jobId);
    if (requestId !== currentRequestId) {
      return;
    }
    job.value = nextJob;
  } catch (error) {
    if (requestId !== currentRequestId) {
      return;
    }
    job.value = null;
    errorMessage.value = getErrorMessage(error, "渲染任务详情加载失败");
  }
}

async function handleRetry(sceneId: string): Promise<void> {
  retryingSceneId.value = sceneId;
  errorMessage.value = "";

  try {
    await retryRenderScene(sceneId);
    ElMessage.success("失败场景已重新入队");
    await loadJob();
  } catch (error) {
    errorMessage.value = getErrorMessage(error, "场景重试失败");
  } finally {
    retryingSceneId.value = "";
  }
}

onMounted(() => {
  void loadJob();
});

watch(
  () => props.jobId,
  () => {
    void loadJob();
  },
);
</script>

<style scoped>
.detail-alert {
  margin-bottom: 14px;
}

.detail-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 16px;
}

.asset-preview-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 14px;
  margin-bottom: 18px;
}

.asset-preview-item {
  min-width: 0;
  overflow: hidden;
  background: #F9FAFB;
  border: 1px solid #E5E7EB;
  border-radius: 8px;
}

.asset-preview-image,
.asset-preview-placeholder {
  display: block;
  width: 100%;
  height: 152px;
}

.asset-preview-placeholder {
  display: grid;
  place-items: center;
  align-content: center;
  gap: 8px;
  color: #6B7280;
  font-size: 13px;
}

.asset-preview-placeholder small {
  color: #9CA3AF;
  font-family: "SFMono-Regular", Consolas, "Liberation Mono", monospace;
  font-size: 11px;
}

.asset-preview-meta {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding: 10px 12px;
  color: #6B7280;
  font-size: 12px;
}

.asset-preview-meta strong {
  min-width: 0;
  overflow: hidden;
  color: #111827;
  font-family: "SFMono-Regular", Consolas, "Liberation Mono", monospace;
  font-size: 11px;
  font-weight: 700;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.asset-empty {
  margin-bottom: 16px;
}

.asset-table-title {
  margin-bottom: 12px;
  color: #111827;
  font-size: 13px;
  font-weight: 700;
}

.timeline-list {
  display: grid;
  gap: 12px;
}

.timeline-item {
  display: grid;
  grid-template-columns: 14px minmax(0, 1fr);
  gap: 10px;
}

.timeline-marker {
  width: 8px;
  height: 8px;
  margin-top: 6px;
  background: #2563EB;
  border-radius: 50%;
}

.timeline-content {
  display: grid;
  gap: 4px;
  min-width: 0;
}

.timeline-content strong {
  color: #111827;
  font-size: 13px;
}

.timeline-content span,
.timeline-content small {
  color: #6B7280;
  font-size: 12px;
}
</style>
