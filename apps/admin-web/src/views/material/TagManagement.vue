<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import { ElMessageBox } from "element-plus";
import { getErrorMessage } from "../../api/client";
import type { MaterialTagGroupItem, MaterialTagItem } from "../../api/material";
import { useMaterialStore } from "../../stores/material";
import { useLocalPagination } from "../../composables/useLocalPagination";

const store = useMaterialStore();
const errorMsg = ref("");
const selectedGroupId = ref("");
const submitting = ref(false);

const groupDialogVisible = ref(false);
const groupEditing = ref(false);
const groupId = ref("");
const groupCode = ref("");
const groupName = ref("");
const groupDescription = ref("");
const groupSortOrder = ref(0);
const groupStatus = ref<"active" | "inactive">("active");

const tagDialogVisible = ref(false);
const tagEditing = ref(false);
const tagId = ref("");
const tagName = ref("");
const tagDescription = ref("");
const tagSortOrder = ref(0);
const tagStatus = ref<"active" | "inactive">("active");

const selectedGroup = computed(
  () => store.tagGroups.find((group) => group.id === selectedGroupId.value)
    ?? store.tagGroups[0]
    ?? null,
);
const {
  currentPage: groupPage,
  pageSize: groupPageSize,
  total: groupTotal,
  pagedItems: pagedTagGroups,
} = useLocalPagination(computed(() => store.tagGroups));
const selectedTags = computed(() => selectedGroup.value?.tags ?? []);
const {
  currentPage: tagPage,
  pageSize: tagPageSize,
  total: tagTotal,
  pagedItems: pagedTags,
} = useLocalPagination(selectedTags, [selectedGroupId]);

function ensureSelectedGroup() {
  if (store.tagGroups.some((group) => group.id === selectedGroupId.value)) return;
  selectedGroupId.value = store.tagGroups[0]?.id ?? "";
}

function selectGroup(group: MaterialTagGroupItem) {
  selectedGroupId.value = group.id;
}

function openCreateGroup() {
  groupEditing.value = false;
  groupId.value = "";
  groupCode.value = "";
  groupName.value = "";
  groupDescription.value = "";
  groupSortOrder.value = store.tagGroups.length * 10 + 10;
  groupStatus.value = "active";
  groupDialogVisible.value = true;
}

function openEditGroup(group: MaterialTagGroupItem) {
  groupEditing.value = true;
  groupId.value = group.id;
  groupCode.value = group.code;
  groupName.value = group.name;
  groupDescription.value = group.description || "";
  groupSortOrder.value = group.sort_order;
  groupStatus.value = group.status === "inactive" ? "inactive" : "active";
  groupDialogVisible.value = true;
}

async function submitGroup() {
  errorMsg.value = "";
  if (!groupName.value.trim() || (!groupEditing.value && !groupCode.value.trim())) {
    errorMsg.value = "标签组 Code 和名称不能为空";
    return;
  }
  submitting.value = true;
  try {
    if (groupEditing.value) {
      await store.editTagGroup(groupId.value, {
        name: groupName.value,
        description: groupDescription.value || null,
        sort_order: groupSortOrder.value,
        status: groupStatus.value,
      });
    } else {
      await store.addTagGroup({
        code: groupCode.value,
        name: groupName.value,
        description: groupDescription.value || null,
        sort_order: groupSortOrder.value,
      });
    }
    groupDialogVisible.value = false;
    ensureSelectedGroup();
  } catch (error) {
    errorMsg.value = getErrorMessage(error);
  } finally {
    submitting.value = false;
  }
}

async function removeGroup(group: MaterialTagGroupItem) {
  try {
    await ElMessageBox.confirm(
      `确定删除标签组「${group.name}」吗？请先删除组内标签。`,
      "删除标签组",
      { confirmButtonText: "确定", cancelButtonText: "取消", type: "warning" },
    );
  } catch {
    return;
  }
  try {
    await store.removeTagGroup(group.id);
    ensureSelectedGroup();
  } catch (error) {
    errorMsg.value = getErrorMessage(error);
  }
}

function openCreateTag() {
  if (!selectedGroup.value) return;
  tagEditing.value = false;
  tagId.value = "";
  tagName.value = "";
  tagDescription.value = "";
  tagSortOrder.value = selectedGroup.value.tags.length * 10 + 10;
  tagStatus.value = "active";
  tagDialogVisible.value = true;
}

function openEditTag(tag: MaterialTagItem) {
  tagEditing.value = true;
  tagId.value = tag.id;
  tagName.value = tag.name;
  tagDescription.value = tag.description || "";
  tagSortOrder.value = tag.sort_order;
  tagStatus.value = tag.status === "inactive" ? "inactive" : "active";
  tagDialogVisible.value = true;
}

async function submitTag() {
  if (!selectedGroup.value) return;
  errorMsg.value = "";
  if (!tagName.value.trim()) {
    errorMsg.value = "标签名称不能为空";
    return;
  }
  submitting.value = true;
  try {
    if (tagEditing.value) {
      await store.editTag(tagId.value, {
        name: tagName.value,
        description: tagDescription.value || null,
        sort_order: tagSortOrder.value,
        status: tagStatus.value,
      });
    } else {
      await store.addTag({
        group_id: selectedGroup.value.id,
        name: tagName.value,
        description: tagDescription.value || null,
        sort_order: tagSortOrder.value,
      });
    }
    tagDialogVisible.value = false;
  } catch (error) {
    errorMsg.value = getErrorMessage(error);
  } finally {
    submitting.value = false;
  }
}

async function removeTag(tag: MaterialTagItem) {
  try {
    await ElMessageBox.confirm(
      `确定删除标签「${tag.name}」吗？已被产品使用的标签不能删除。`,
      "删除标签",
      { confirmButtonText: "确定", cancelButtonText: "取消", type: "warning" },
    );
  } catch {
    return;
  }
  try {
    await store.removeTag(tag.id);
  } catch (error) {
    errorMsg.value = getErrorMessage(error);
  }
}

onMounted(async () => {
  await store.loadTagGroups();
  ensureSelectedGroup();
});
</script>

<template>
  <div class="tag-page">
    <el-alert
      v-if="errorMsg || store.error"
      :title="errorMsg || store.error"
      type="error"
      show-icon
      @close="errorMsg = ''; store.clearError()"
    />

    <section class="content-panel tag-guide">
      标签是独立于类目的自定义属性，按标签组维护；产品可跨标签组选择多个标签。
    </section>

    <section class="tag-maintenance-grid">
      <div class="content-panel tag-panel" data-section="tag-group-maintenance">
        <div class="panel-heading">
          <div>
            <h3>标签组</h3>
            <p>例如产地、风格、材质、适用空间。</p>
          </div>
          <el-button type="primary" @click="openCreateGroup">新建标签组</el-button>
        </div>

        <div class="group-list" v-loading="store.tagsLoading">
          <button
            v-for="group in pagedTagGroups"
            :key="group.id"
            class="group-row"
            :class="{ active: selectedGroup?.id === group.id }"
            :data-tag-group="group.id"
            @click="selectGroup(group)"
          >
            <span>
              <strong>{{ group.name }}</strong>
              <small>{{ group.code }}</small>
            </span>
            <span>{{ group.tags.length }} 个标签</span>
          </button>
          <el-empty v-if="!store.tagsLoading && store.tagGroups.length === 0" description="暂无标签组" />
          <div v-if="groupTotal > 0" class="local-pagination">
            <el-pagination
              v-model:current-page="groupPage"
              v-model:page-size="groupPageSize"
              :page-sizes="[10, 20, 50, 100]"
              :total="groupTotal"
              background
              layout="total, sizes, prev, pager, next"
              size="small"
            />
          </div>
        </div>

        <div v-if="selectedGroup" class="panel-foot-actions">
          <el-button size="small" @click="openEditGroup(selectedGroup)">编辑标签组</el-button>
          <el-button size="small" type="danger" plain @click="removeGroup(selectedGroup)">删除标签组</el-button>
        </div>
      </div>

      <div class="content-panel tag-panel" data-section="tag-maintenance">
        <div class="panel-heading">
          <div>
            <h3>{{ selectedGroup?.name || "-" }}下的标签</h3>
            <p>停用标签不会出现在产品新增和编辑的可选项中。</p>
          </div>
          <el-button type="primary" :disabled="!selectedGroup" @click="openCreateTag">新建标签</el-button>
        </div>

        <el-table
          :data="pagedTags"
          v-loading="store.tagsLoading"
          row-key="id"
          class="data-table"
          empty-text="暂无标签"
        >
          <el-table-column prop="name" label="标签名称" min-width="150" />
          <el-table-column label="状态" width="90">
            <template #default="{ row }">
              <el-tag :type="row.status === 'active' ? 'success' : 'info'" size="small">
                {{ row.status === "active" ? "启用" : "停用" }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column prop="sort_order" label="排序" width="80" />
          <el-table-column label="操作" width="140" fixed="right">
            <template #default="{ row }">
              <el-button link type="primary" size="small" @click="openEditTag(row)">编辑</el-button>
              <el-button link type="danger" size="small" @click="removeTag(row)">删除</el-button>
            </template>
          </el-table-column>
        </el-table>
        <div v-if="tagTotal > 0" class="local-pagination">
          <el-pagination
            v-model:current-page="tagPage"
            v-model:page-size="tagPageSize"
            :page-sizes="[10, 20, 50, 100]"
            :total="tagTotal"
            background
            layout="total, sizes, prev, pager, next"
            size="small"
          />
        </div>
      </div>
    </section>

    <el-dialog v-model="groupDialogVisible" :title="groupEditing ? '编辑标签组' : '新建标签组'" width="480px">
      <el-form label-position="top">
        <el-form-item v-if="!groupEditing" label="标签组 Code">
          <el-input v-model="groupCode" placeholder="如：origin" />
        </el-form-item>
        <el-form-item label="标签组名称"><el-input v-model="groupName" /></el-form-item>
        <el-form-item label="说明（选填）">
          <el-input v-model="groupDescription" type="textarea" :rows="2" />
        </el-form-item>
        <el-form-item label="排序">
          <el-input-number v-model="groupSortOrder" :min="0" style="width: 100%" />
        </el-form-item>
        <el-form-item v-if="groupEditing" label="状态">
          <el-radio-group v-model="groupStatus">
            <el-radio-button value="active">启用</el-radio-button>
            <el-radio-button value="inactive">停用</el-radio-button>
          </el-radio-group>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="groupDialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="submitting" @click="submitGroup">保存</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="tagDialogVisible" :title="tagEditing ? '编辑标签' : '新建标签'" width="480px">
      <el-form label-position="top">
        <el-form-item label="所属标签组">
          <el-input :model-value="selectedGroup?.name || ''" disabled />
        </el-form-item>
        <el-form-item label="标签名称"><el-input v-model="tagName" /></el-form-item>
        <el-form-item label="说明（选填）">
          <el-input v-model="tagDescription" type="textarea" :rows="2" />
        </el-form-item>
        <el-form-item label="排序">
          <el-input-number v-model="tagSortOrder" :min="0" style="width: 100%" />
        </el-form-item>
        <el-form-item v-if="tagEditing" label="状态">
          <el-radio-group v-model="tagStatus">
            <el-radio-button value="active">启用</el-radio-button>
            <el-radio-button value="inactive">停用</el-radio-button>
          </el-radio-group>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="tagDialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="submitting" @click="submitTag">保存</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.tag-page {
  display: flex;
  flex-direction: column;
  gap: 18px;
}

.tag-guide {
  color: var(--color-text-muted);
  line-height: 1.6;
}

.tag-maintenance-grid {
  display: grid;
  grid-template-columns: minmax(280px, 0.85fr) minmax(0, 1.6fr);
  gap: 18px;
}

.tag-panel {
  min-width: 0;
}

.local-pagination {
  display: flex;
  justify-content: flex-end;
  margin-top: var(--spacing-card);
}

.panel-heading {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 16px;
  margin-bottom: 16px;
}

.panel-heading h3,
.panel-heading p {
  margin: 0;
}

.panel-heading p {
  margin-top: 5px;
  color: var(--color-text-muted);
}

.group-list {
  display: grid;
  gap: 8px;
}

.group-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  width: 100%;
  padding: 12px;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-button);
  background: #fff;
  color: var(--color-text-secondary);
  text-align: left;
  cursor: pointer;
}

.group-row.active {
  border-color: var(--color-primary);
  background: var(--color-primary-light);
}

.group-row span:first-child {
  display: grid;
  gap: 3px;
}

.group-row small {
  color: var(--color-text-muted);
}

.panel-foot-actions {
  display: flex;
  gap: 8px;
  margin-top: 14px;
}

@media (max-width: 980px) {
  .tag-maintenance-grid {
    grid-template-columns: 1fr;
  }
}
</style>
