<script setup lang="ts">
import { computed, ref, watch } from "vue";
import PermissionPicker from "./PermissionPicker.vue";
import type { PermissionInfo } from "../../api/client";

const props = defineProps<{
  visible: boolean;
  isEdit: boolean;
  initialName: string;
  initialDescription: string;
  initialPermissions: string[];
  availablePermissions: PermissionInfo[];
  submitting: boolean;
  formError: string;
  profileLocked?: boolean;
  lockedPermissions?: string[];
  permissionNote?: string;
}>();

const emit = defineEmits<{
  (e: "update:visible", value: boolean): void;
  (e: "submit", data: {
    name: string; description: string; permissions: string[];
  }): void;
  (e: "clear-error"): void;
}>();

const formName = ref("");
const formDescription = ref("");
const formPermissions = ref<string[]>([]);
const nameError = ref("");
const dialogTitle = computed(() => {
  if (props.profileLocked) return "编辑权限";
  return props.isEdit ? "编辑角色" : "新建角色";
});

watch(
  () => props.visible,
  (v) => {
    if (v) {
      formName.value = props.initialName;
      formDescription.value = props.initialDescription;
      formPermissions.value = [...props.initialPermissions];
      nameError.value = "";
    }
  },
);

function handleClose() {
  if (props.submitting) return;
  emit("update:visible", false);
}

function handleSubmit() {
  if (props.submitting) return;
  const name = formName.value.trim();
  nameError.value = name ? "" : "请输入角色名称";
  if (!name) return;
  emit("submit", {
    name,
    description: formDescription.value.trim() || "",
    permissions: [...formPermissions.value],
  });
}

function clearNameError() {
  nameError.value = "";
  emit("clear-error");
}

function clearFormError() {
  emit("clear-error");
}

function updatePermissions(value: string[]) {
  formPermissions.value = value;
  emit("clear-error");
}

function handleVisibleChange(value: boolean) {
  if (!props.submitting || value) {
    emit("update:visible", value);
  }
}
</script>

<template>
  <el-dialog
    :model-value="visible"
    :title="dialogTitle"
    :width="isEdit && !profileLocked ? '520px' : '720px'"
    :close-on-click-modal="!submitting"
    :close-on-press-escape="!submitting"
    @update:model-value="handleVisibleChange"
  >
    <el-alert
      v-if="formError"
      :title="formError"
      type="error"
      :closable="false"
      show-icon
      class="form-error"
    />
    <el-form label-position="top" @submit.prevent="handleSubmit">
      <el-form-item label="角色名称" required>
        <el-input
          v-model="formName"
          placeholder="如：材料管理员"
          maxlength="128"
          :disabled="profileLocked"
          @input="clearNameError"
        />
        <div class="field-hint">
          {{ profileLocked
            ? "系统角色的名称和描述不能修改。权限调整只影响本租户。"
            : "角色 Code 将由系统根据名称自动生成，创建后保持不变。" }}
        </div>
        <div v-if="nameError" class="field-error" role="alert">{{ nameError }}</div>
      </el-form-item>
      <el-form-item label="描述（选填）">
        <el-input
          v-model="formDescription"
          type="textarea"
          :rows="2"
          placeholder="简要说明该角色的职责"
          :disabled="profileLocked"
          @input="clearFormError"
        />
      </el-form-item>
      <el-form-item label="权限点">
        <div v-if="permissionNote" class="field-hint permission-note">{{ permissionNote }}</div>
        <PermissionPicker
          :model-value="formPermissions"
          :permissions="availablePermissions"
          :locked-codes="lockedPermissions"
          @update:model-value="updatePermissions"
        />
      </el-form-item>
    </el-form>
    <template #footer>
      <el-button :disabled="submitting" @click="handleClose">取消</el-button>
      <el-button type="primary" :loading="submitting" @click="handleSubmit">
        {{ isEdit ? "保存" : "创建" }}
      </el-button>
    </template>
  </el-dialog>
</template>

<style scoped>
.field-hint {
  margin-top: 6px;
  color: var(--color-text-muted);
  font-size: var(--font-size-caption);
  line-height: 1.4;
}

.permission-note {
  margin-top: 0;
  margin-bottom: 8px;
}

.field-error {
  margin-top: calc(var(--spacing-card) / 4);
  color: var(--color-danger);
  font-size: var(--font-size-caption);
  line-height: 1.4;
}
</style>
