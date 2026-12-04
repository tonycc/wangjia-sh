<script setup lang="ts">
import { computed, onMounted, ref, watch } from "vue";
import { ElMessage } from "element-plus";
import { Search } from "@element-plus/icons-vue";
import { getErrorMessage } from "../../api/client";
import {
  assigneeCaption,
  formatDateTime,
  listInFlightInstances,
  readBatchSummary,
  reassignWorkflowTask,
  SOURCE_KIND_LABELS,
  type WorkflowInstanceSummary,
  type WorkflowRoleOption,
} from "../../api/workflow";

// 在途批次监控与转交：审核人无人处理时，管理员把当前节点待办转交给其他角色或同角色内的指定人员
const props = defineProps<{ roles: WorkflowRoleOption[] }>();
const emit = defineEmits<{ error: [message: string]; reassigned: [] }>();

const MAX_NODE_APPROVERS = 20;

const roleById = computed(() => new Map(props.roles.map((role) => [role.id, role])));
// 供应商角色与无审核权限角色不可选；0 人角色展示但禁用
const roleOptions = computed(() => props.roles.filter((role) => role.has_review_permission && !role.is_supplier_role));

function roleLabel(role: WorkflowRoleOption) {
  return `${role.name}（${role.member_count} 人）`;
}

const inFlightItems = ref<WorkflowInstanceSummary[]>([]);
const inFlightTotal = ref(0);
const inFlightLoading = ref(false);
const inFlightKeyword = ref("");
const inFlightPage = ref(1);
const inFlightPageSize = ref(20);

async function loadInFlight() {
  inFlightLoading.value = true;
  try {
    const response = await listInFlightInstances({
      keyword: inFlightKeyword.value.trim(),
      page: inFlightPage.value,
      page_size: inFlightPageSize.value,
    });
    inFlightItems.value = response.items;
    inFlightTotal.value = response.total;
  } catch (error) {
    emit("error", getErrorMessage(error, "在途批次加载失败"));
  } finally {
    inFlightLoading.value = false;
  }
}

function searchInFlight() {
  inFlightPage.value = 1;
  void loadInFlight();
}

watch([inFlightPage, inFlightPageSize], () => {
  void loadInFlight();
});

const reassignVisible = ref(false);
const reassignTarget = ref<WorkflowInstanceSummary | null>(null);
const reassignRoleId = ref("");
const reassignUserIds = ref<string[]>([]);
const reassignComment = ref("");
const reassignError = ref("");
const reassigning = ref(false);

const reassignMembers = computed(() => roleById.value.get(reassignRoleId.value)?.members ?? []);

watch(reassignRoleId, () => {
  reassignUserIds.value = [];
});

function openReassign(row: WorkflowInstanceSummary) {
  reassignTarget.value = row;
  reassignRoleId.value = "";
  reassignUserIds.value = [];
  reassignComment.value = "";
  reassignError.value = "";
  reassignVisible.value = true;
}

async function submitReassign() {
  const target = reassignTarget.value;
  if (!target?.current_task_id) return;
  if (!reassignRoleId.value) {
    reassignError.value = "请选择接收角色";
    return;
  }
  if (!reassignComment.value.trim()) {
    reassignError.value = "请填写转交原因";
    return;
  }
  reassigning.value = true;
  reassignError.value = "";
  try {
    await reassignWorkflowTask(target.current_task_id, {
      assignee_role_id: reassignRoleId.value,
      assignee_user_ids: [...reassignUserIds.value],
      comment: reassignComment.value.trim(),
    });
    reassignVisible.value = false;
    ElMessage.success("已转交");
    emit("reassigned");
    await loadInFlight();
  } catch (error) {
    reassignError.value = getErrorMessage(error, "转交失败");
  } finally {
    reassigning.value = false;
  }
}

function currentAssigneeText(row: WorkflowInstanceSummary) {
  return assigneeCaption(row.current_assignee_role_name, row.assignee_mode, row.current_assignee_user_names);
}

function batchNo(row: WorkflowInstanceSummary) {
  return readBatchSummary(row.summary).batch_no ?? "-";
}

function sourceText(row: WorkflowInstanceSummary) {
  const summary = readBatchSummary(row.summary);
  const kind = summary.source_kind ? SOURCE_KIND_LABELS[summary.source_kind] : "";
  return [kind, summary.source_party_name || "运营方自建"].filter(Boolean).join(" · ");
}

defineExpose({ reload: loadInFlight });

onMounted(() => {
  void loadInFlight();
});
</script>

<template>
  <section class="content-panel">
    <div class="panel-heading">
      <div class="heading-text">
        <h2 class="panel-title">在途批次监控与转交</h2>
        <p class="panel-subtitle">审核人无人处理时，可将当前节点待办转交给其他角色或同角色内的指定人员</p>
      </div>
    </div>
    <div class="in-flight-toolbar">
      <div class="filter-bar">
        <el-input
          v-model="inFlightKeyword"
          class="keyword-input"
          clearable
          :prefix-icon="Search"
          placeholder="搜索批次名称"
          @keyup.enter="searchInFlight"
          @clear="searchInFlight"
        />
        <el-button @click="searchInFlight">查询</el-button>
      </div>
    </div>
    <el-table
      v-loading="inFlightLoading"
      :data="inFlightItems"
      class="data-table"
      empty-text="暂无在途批次"
      row-key="id"
    >
      <el-table-column label="批次号" width="210">
        <template #default="{ row }"><span class="code-text">{{ batchNo(row) }}</span></template>
      </el-table-column>
      <el-table-column label="批次名称与来源" min-width="220">
        <template #default="{ row }">
          <div class="cell-main">{{ row.title }}</div>
          <div class="cell-sub">{{ sourceText(row) }}</div>
        </template>
      </el-table-column>
      <el-table-column label="适用流程" min-width="140">
        <template #default="{ row }">{{ row.definition_scope_name || "默认流程" }}</template>
      </el-table-column>
      <el-table-column label="产品数量" width="110">
        <template #default="{ row }">{{ row.counts.total }} 款</template>
      </el-table-column>
      <el-table-column label="当前节点" min-width="200">
        <template #default="{ row }">
          <span class="status-tag processing">节点 {{ row.current_step_order }}/{{ row.total_steps }}</span>
          <div class="cell-sub">{{ row.current_node_name || "-" }} · {{ currentAssigneeText(row) }}</div>
          <div v-if="row.assignee_mode === 'fallback'" class="cell-sub is-danger" data-field="assignee-fallback">
            指定人员已失效，已放开给整个角色
          </div>
        </template>
      </el-table-column>
      <el-table-column label="发起人" width="140">
        <template #default="{ row }">{{ row.applicant_name || "-" }}</template>
      </el-table-column>
      <el-table-column label="提交时间" width="160">
        <template #default="{ row }">{{ formatDateTime(row.submitted_at) }}</template>
      </el-table-column>
      <el-table-column label="操作" width="100" fixed="right">
        <template #default="{ row }">
          <el-button
            v-if="row.current_task_id"
            link
            type="primary"
            size="small"
            data-action="reassign"
            @click="openReassign(row)"
          >
            转交
          </el-button>
        </template>
      </el-table-column>
    </el-table>
    <div v-if="inFlightTotal > 0" class="list-pagination">
      <el-pagination
        v-model:current-page="inFlightPage"
        v-model:page-size="inFlightPageSize"
        :page-sizes="[10, 20, 50, 100]"
        :total="inFlightTotal"
        background
        layout="total, sizes, prev, pager, next"
        size="small"
      />
    </div>
    <el-dialog v-model="reassignVisible" title="转交当前节点待办" width="520px">
      <el-alert v-if="reassignError" :title="reassignError" type="error" show-icon :closable="false" />
      <el-form label-position="top" @submit.prevent>
        <el-form-item label="批次">
          <span>{{ reassignTarget?.title }}（当前：{{ reassignTarget ? currentAssigneeText(reassignTarget) : "-" }}）</span>
        </el-form-item>
        <el-form-item label="接收角色" required>
          <el-select v-model="reassignRoleId" placeholder="选择接收角色" filterable data-field="reassign-role">
            <el-option
              v-for="role in roleOptions"
              :key="role.id"
              :label="roleLabel(role)"
              :value="role.id"
              :disabled="role.member_count < 1"
            />
          </el-select>
        </el-form-item>
        <el-form-item label="指定人员">
          <el-select
            v-model="reassignUserIds"
            multiple
            filterable
            collapse-tags
            collapse-tags-tooltip
            :max-collapse-tags="3"
            :multiple-limit="MAX_NODE_APPROVERS"
            :disabled="!reassignRoleId"
            :placeholder="reassignRoleId ? '不选则该角色全部成员可审批' : '请先选择接收角色'"
            data-field="reassign-users"
          >
            <el-option v-for="member in reassignMembers" :key="member.id" :label="member.name" :value="member.id" />
          </el-select>
        </el-form-item>
        <el-form-item label="转交原因" required>
          <el-input
            v-model="reassignComment"
            type="textarea"
            :rows="3"
            maxlength="1000"
            placeholder="如：原审核人休假，转交运营主管处理"
            data-field="reassign-comment"
          />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="reassignVisible = false">取消</el-button>
        <el-button type="primary" :loading="reassigning" data-action="confirm-reassign" @click="submitReassign">确认转交</el-button>
      </template>
    </el-dialog>
  </section>
</template>

<style scoped>
.heading-text .panel-title {
  margin: 0;
}
.panel-subtitle {
  margin: 4px 0 0;
  font-size: var(--font-size-caption);
  color: var(--color-text-secondary);
}
.in-flight-toolbar {
  margin-bottom: 12px;
}
.keyword-input {
  width: 240px;
}
.cell-main {
  color: var(--color-text-heading);
}
.cell-sub {
  margin-top: 2px;
  font-size: var(--font-size-caption);
  color: var(--color-text-secondary);
}
.cell-sub.is-danger {
  color: var(--color-danger);
}
.list-pagination {
  display: flex;
  justify-content: flex-end;
  padding-top: var(--spacing-section);
}
</style>
