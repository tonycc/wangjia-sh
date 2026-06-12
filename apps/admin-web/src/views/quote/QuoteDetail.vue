<script setup lang="ts">
import { computed, onMounted, ref, watch } from "vue";
import { useRoute, useRouter } from "vue-router";
import { ElMessageBox } from "element-plus";
import { useQuoteStore } from "../../stores/quote";
import { useIdentityStore } from "../../stores/identity";
import { getErrorMessage } from "../../api/client";
import BomTable from "./BomTable.vue";
import ExportDialog from "./ExportDialog.vue";

const route = useRoute();
const router = useRouter();
const store = useQuoteStore();
const identity = useIdentityStore();

const canWrite = identity.hasPermission("quote:write");
const canExport = identity.hasPermission("quote:export");

const quoteId = computed(() => route.params.id as string);

const exportDialogVisible = ref(false);

const notFound = ref(false);

async function loadDetail() {
  store.error = "";
  notFound.value = false;
  try {
    await store.fetchDetail(quoteId.value);
    if (!store.currentQuote) {
      notFound.value = true;
    }
  } catch (err) {
    // If we get a 404-like error, show not found
    if (getErrorMessage(err).includes("404") || getErrorMessage(err).includes("不存在")) {
      notFound.value = true;
    }
  }
}

async function handleArchive() {
  const quote = store.currentQuote;
  if (!quote) return;
  try {
    await ElMessageBox.confirm(
      `确定要归档报价项目「${quote.name}」吗？`,
      "归档确认",
      { confirmButtonText: "确定", cancelButtonText: "取消", type: "warning" },
    );
  } catch {
    return;
  }
  try {
    await store.archive(quote.id);
  } catch (err) {
    ElMessageBox.alert(getErrorMessage(err), "操作失败");
  }
}

function statusTagType(status: string): "success" | "info" | "warning" {
  if (status === "active") return "success";
  if (status === "archived") return "info";
  return "warning";
}

function statusLabel(status: string): string {
  if (status === "active") return "活跃";
  if (status === "archived") return "已归档";
  return status;
}

function formatTime(t: string | null | undefined): string {
  if (!t) return "-";
  return new Date(t).toLocaleString();
}

function sceneSubtotal(scene: { bom_items?: Array<{ subtotal?: string | null }> }): string {
  const items = scene.bom_items;
  if (!items || items.length === 0) return "-";
  let total = 0;
  let hasAny = false;
  for (const item of items) {
    if (item.subtotal) {
      total += parseFloat(item.subtotal) || 0;
      hasAny = true;
    }
  }
  return hasAny ? `¥ ${total.toFixed(2)}` : "-";
}

function importStatusLabel(status: string): string {
  if (status === "completed") return "导入完成";
  if (status === "processing") return "导入中";
  if (status === "failed") return "导入失败";
  return status;
}

function importStatusTagType(status: string): "success" | "warning" | "danger" | "info" {
  if (status === "completed") return "success";
  if (status === "processing") return "warning";
  if (status === "failed") return "danger";
  return "info";
}

onMounted(() => {
  loadDetail();
});

watch(quoteId, () => {
  loadDetail();
});
</script>

<template>
  <div class="quote-detail-page">
    <!-- 404 / Error -->
    <div v-if="notFound && !store.detailLoading" class="content-panel">
      <el-empty description="报价项目不存在">
        <el-button type="primary" @click="router.push('/supply/quote/list')">
          返回列表
        </el-button>
      </el-empty>
    </div>

    <template v-else>
      <el-alert
        v-if="store.error"
        :title="store.error"
        type="error"
        show-icon
        @close="store.error = ''"
      />

      <!-- Loading -->
      <div v-if="store.detailLoading" class="content-panel">
        <div v-loading="true" style="min-height: 200px" />
      </div>

      <!-- Project Info Card -->
      <div v-if="store.currentQuote" class="content-panel">
        <div class="panel-toolbar">
          <el-button text @click="router.push('/supply/quote/list')">
            &larr; 返回报价列表
          </el-button>
          <div class="toolbar-actions">
            <el-button
              v-if="canExport"
              type="primary"
              @click="exportDialogVisible = true"
            >
              导出
            </el-button>
            <el-button
              v-if="canWrite && store.currentQuote?.status === 'active'"
              type="warning"
              @click="handleArchive"
            >
              归档项目
            </el-button>
          </div>
        </div>
        <h3 class="panel-title">项目信息</h3>
        <div class="info-grid">
          <div class="info-item">
            <span class="info-label">编号</span>
            <span class="code-text">{{ store.currentQuote.code }}</span>
          </div>
          <div class="info-item">
            <span class="info-label">项目名称</span>
            <span class="info-value">{{ store.currentQuote.name }}</span>
          </div>
          <div class="info-item">
            <span class="info-label">客户</span>
            <span class="info-value">{{ store.currentQuote.client_name }}</span>
          </div>
          <div class="info-item">
            <span class="info-label">地址</span>
            <span class="info-value">{{ store.currentQuote.address }}</span>
          </div>
          <div class="info-item">
            <span class="info-label">状态</span>
            <el-tag :type="statusTagType(store.currentQuote.status)" size="small">
              {{ statusLabel(store.currentQuote.status) }}
            </el-tag>
          </div>
          <div class="info-item">
            <span class="info-label">创建时间</span>
            <span class="info-value">{{ formatTime(store.currentQuote.created_at) }}</span>
          </div>
          <div class="info-item">
            <span class="info-label">更新时间</span>
            <span class="info-value">{{ formatTime(store.currentQuote.updated_at) }}</span>
          </div>
        </div>

        <!-- Import info if exists -->
        <div v-if="store.currentQuote.active_import" class="import-info">
          <h4 class="section-subtitle">SU 导入信息</h4>
          <div class="info-grid">
            <div class="info-item">
              <span class="info-label">导入状态</span>
              <el-tag
                :type="importStatusTagType(store.currentQuote.active_import.status)"
                size="small"
              >
                {{ importStatusLabel(store.currentQuote.active_import.status) }}
              </el-tag>
            </div>
            <div class="info-item">
              <span class="info-label">协议版本</span>
              <span class="info-value">{{ store.currentQuote.active_import.protocol_version }}</span>
            </div>
            <div class="info-item">
              <span class="info-label">插件版本</span>
              <span class="info-value">{{ store.currentQuote.active_import.plugin_version }}</span>
            </div>
            <div class="info-item">
              <span class="info-label">SU 版本</span>
              <span class="info-value">{{ store.currentQuote.active_import.su_version }}</span>
            </div>
            <div class="info-item">
              <span class="info-label">导入时间</span>
              <span class="info-value">{{ formatTime(store.currentQuote.active_import.created_at) }}</span>
            </div>
          </div>
        </div>
      </div>

      <!-- Summary -->
      <div v-if="store.currentQuote" class="metric-grid">
        <div class="metric-card">
          <div class="metric-label">总计金额</div>
          <div class="metric-value">
            {{ store.currentQuote.total_amount ? `¥ ${parseFloat(store.currentQuote.total_amount).toFixed(2)}` : "-" }}
          </div>
        </div>
        <div class="metric-card">
          <div class="metric-label">BoM 项数</div>
          <div class="metric-value">{{ store.currentQuote.bom_count }}</div>
        </div>
        <div class="metric-card">
          <div class="metric-label">未映射项</div>
          <div class="metric-value">{{ store.currentQuote.unmapped_count }}</div>
        </div>
        <div class="metric-card">
          <div class="metric-label">场景数</div>
          <div class="metric-value">{{ store.currentQuote.scenes?.length ?? 0 }}</div>
        </div>
      </div>

      <!-- Empty BoM -->
      <div
        v-if="store.currentQuote && store.currentQuote.bom_count === 0"
        class="content-panel"
      >
        <el-empty description="暂无 BoM 数据" />
      </div>

      <!-- Scenes & BoM -->
      <div
        v-if="store.currentQuote && store.currentQuote.scenes && store.currentQuote.scenes.length > 0"
        class="content-panel"
      >
        <h3 class="panel-title">场景与材料清单</h3>
        <el-collapse>
          <el-collapse-item
            v-for="scene in store.currentQuote.scenes"
            :key="scene.id"
            :title="`${scene.name} (${scene.code})`"
          >
            <template #title>
              <div class="scene-title-row">
                <span>{{ scene.name }} <span class="code-text">{{ scene.code }}</span></span>
                <span class="scene-meta">
                  面积 {{ scene.area_m2 }} m&sup2;
                  | {{ scene.bom_items?.length ?? 0 }} 项
                  | 小计 {{ sceneSubtotal(scene) }}
                </span>
              </div>
            </template>
            <BomTable
              v-if="scene.bom_items && scene.bom_items.length > 0"
              :bom-items="scene.bom_items"
              :can-write="canWrite"
              :quote-id="quoteId"
            />
            <el-empty
              v-else
              description="该场景暂无材料项"
              :image-size="60"
            />
          </el-collapse-item>
        </el-collapse>
      </div>
    </template>

    <ExportDialog
      v-if="canExport"
      v-model:visible="exportDialogVisible"
      :quote-id="quoteId"
    />
  </div>
</template>

<style scoped>
.quote-detail-page {
  display: flex;
  flex-direction: column;
  gap: 18px;
}
.toolbar-actions {
  display: flex;
  gap: 8px;
  align-items: center;
}
.info-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(260px, 1fr));
  gap: 12px;
}
.info-item {
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.info-label {
  font-size: 12px;
  color: #667166;
}
.info-value {
  font-size: 14px;
  color: #202722;
}
.import-info {
  margin-top: 20px;
  padding-top: 16px;
  border-top: 1px solid #dde5d9;
}
.section-subtitle {
  margin: 0 0 12px;
  font-size: 14px;
  font-weight: 600;
  color: #202722;
}
.scene-title-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  width: 100%;
  padding-right: 16px;
}
.scene-meta {
  font-size: 12px;
  color: #667166;
  font-weight: 400;
}
</style>
