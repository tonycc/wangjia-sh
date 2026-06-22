<script setup lang="ts">
import { onMounted, computed } from "vue";
import { useRouter } from "vue-router";
import { useIdentityStore } from "../../stores/identity";
import { useProjectStore } from "../../stores/project";

const props = defineProps<{ projectId: string }>();
const router = useRouter();
const identity = useIdentityStore();
const store = useProjectStore();

const canWrite = computed(() => identity.hasPermission("quantity:write"));

function goBack() {
  router.push("/supply/projects");
}

function editProject() {
  router.push({ path: "/supply/projects", query: { edit: props.projectId } });
}

onMounted(() => store.loadProject(props.projectId));
</script>

<template>
  <div class="project-detail-page" v-loading="store.detailLoading">
    <el-alert
      v-if="store.error"
      :title="store.error"
      type="error"
      show-icon
      @close="store.error = ''"
    />

    <template v-else-if="store.currentProject">
      <div class="page-actions">
        <el-button @click="goBack">返回项目列表</el-button>
        <el-button v-if="canWrite" type="primary" @click="editProject">编辑项目</el-button>
      </div>

      <div class="content-panel">
        <h3 class="panel-title">项目基础信息</h3>
        <el-descriptions :column="2" border>
          <el-descriptions-item label="项目编号">
            <span class="code-text">{{ store.currentProject.code }}</span>
          </el-descriptions-item>
          <el-descriptions-item label="项目名称">{{ store.currentProject.name }}</el-descriptions-item>
          <el-descriptions-item label="客户名称">{{ store.currentProject.clientName || "-" }}</el-descriptions-item>
          <el-descriptions-item label="负责设计师">{{ store.currentProject.designerName || "-" }}</el-descriptions-item>
          <el-descriptions-item label="联系电话">{{ store.currentProject.phone || "-" }}</el-descriptions-item>
          <el-descriptions-item label="项目地址">{{ store.currentProject.address || "-" }}</el-descriptions-item>
          <el-descriptions-item label="创建时间">{{ store.currentProject.createdAt }}</el-descriptions-item>
          <el-descriptions-item label="更新时间">{{ store.currentProject.updatedAt }}</el-descriptions-item>
          <el-descriptions-item label="备注" :span="2">{{ store.currentProject.remark || "-" }}</el-descriptions-item>
        </el-descriptions>
      </div>

      <div class="content-panel su-guide">
        <h3 class="panel-title">SU 建模说明</h3>
        <p>设计师请使用项目编号 <strong>{{ store.currentProject.code }}</strong> 在 SketchUp 中建模。</p>
        <p class="guide-note">后续接入 SU 推送后，智能算量数据将按该项目编号关联。本期仅展示前端模拟数据。</p>
      </div>
    </template>
  </div>
</template>

<style scoped>
.project-detail-page { display: flex; flex-direction: column; gap: 18px; }
.page-actions { display: flex; justify-content: flex-end; gap: 10px; }
.panel-title { margin: 0 0 16px; font-size: 16px; color: var(--color-text-heading); }
.su-guide p { margin: 0 0 8px; color: var(--color-text-secondary); }
.su-guide .guide-note { margin-bottom: 0; color: var(--color-text-muted); font-size: 13px; }
</style>
