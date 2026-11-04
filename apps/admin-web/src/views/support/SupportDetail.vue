<script setup lang="ts">
import { onMounted, ref, watch } from "vue";
import { ElMessage, ElMessageBox } from "element-plus";
import SupportReplyDialog from "../../components/support/SupportReplyDialog.vue";
import SupportThread from "../../components/support/SupportThread.vue";
import {
  closeAdminSupportTicket,
  getAdminSupportTicket,
  getErrorMessage,
  replyAdminSupportTicket,
  type SupportTicketDetail,
} from "../../api/client";
import { formatSupportTime, roleLabel, supportStatusClass, supportStatusLabel } from "./labels";

const props = defineProps<{ ticketId: string }>();

const ticket = ref<SupportTicketDetail | null>(null);
const loading = ref(false);
const error = ref("");
const replyVisible = ref(false);
const replySending = ref(false);
const replyError = ref("");

async function load() {
  loading.value = true;
  error.value = "";
  try {
    ticket.value = await getAdminSupportTicket(props.ticketId);
  } catch (err) {
    ticket.value = null;
    error.value = getErrorMessage(err, "工单加载失败");
  } finally {
    loading.value = false;
  }
}

async function submitReply(body: string) {
  replySending.value = true;
  replyError.value = "";
  try {
    ticket.value = await replyAdminSupportTicket(props.ticketId, body);
    replyVisible.value = false;
    ElMessage.success("已回复");
  } catch (err) {
    replyError.value = getErrorMessage(err, "回复失败");
  } finally {
    replySending.value = false;
  }
}

async function closeTicket() {
  if (!ticket.value) return;
  try {
    await ElMessageBox.confirm("关闭后不能再回复，用户需要新开一张工单。", "关闭工单", {
      confirmButtonText: "关闭工单",
      cancelButtonText: "取消",
      type: "warning",
    });
  } catch {
    return;
  }
  try {
    ticket.value = await closeAdminSupportTicket(props.ticketId);
    ElMessage.success("已关闭");
  } catch (err) {
    error.value = getErrorMessage(err, "关闭失败");
  }
}

onMounted(load);
watch(() => props.ticketId, load);
</script>

<template>
  <div v-loading="loading" class="ops-page">
    <el-alert v-if="error" :title="error" type="error" show-icon @close="error = ''" />

    <section v-if="ticket" class="content-panel">
      <div class="panel-toolbar">
        <div class="panel-title">基础信息</div>
        <div v-if="ticket.status !== 'closed'" class="panel-actions">
          <el-button type="primary" @click="replyError = ''; replyVisible = true">回复</el-button>
          <el-button @click="closeTicket">关闭工单</el-button>
        </div>
      </div>
      <el-descriptions :column="2" border>
        <el-descriptions-item label="编号">
          <span class="code-text">{{ ticket.id }}</span>
        </el-descriptions-item>
        <el-descriptions-item label="状态">
          <span class="status-tag" :class="supportStatusClass(ticket.status)">
            {{ supportStatusLabel(ticket.status) }}
          </span>
        </el-descriptions-item>
        <el-descriptions-item label="提交人">{{ ticket.submitter_display_name }}</el-descriptions-item>
        <el-descriptions-item label="角色">{{ roleLabel(ticket.roles) }}</el-descriptions-item>
        <el-descriptions-item label="问题">{{ ticket.subject }}</el-descriptions-item>
        <el-descriptions-item label="更新">{{ formatSupportTime(ticket.updated_at) }}</el-descriptions-item>
      </el-descriptions>
    </section>

    <section v-if="ticket" class="content-panel">
      <div class="panel-title">对话记录</div>
      <SupportThread :messages="ticket.messages" />
      <p v-if="ticket.status === 'closed'" class="muted closed-note">已关闭，不能再回复。</p>
    </section>

    <SupportReplyDialog
      v-if="replyVisible"
      v-model="replyVisible"
      :ticket="ticket"
      :sending="replySending"
      :error="replyError"
      @submit="submitReply"
    />
  </div>
</template>

<style scoped>
.closed-note { margin-top: 12px; }
</style>
