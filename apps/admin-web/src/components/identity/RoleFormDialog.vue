<script setup lang="ts">
import { ref, watch } from "vue";
import PermissionPicker from "./PermissionPicker.vue";

const props = defineProps<{
  visible: boolean;
  isEdit: boolean;
  initialCode: string;
  initialName: string;
  initialDescription: string;
  initialPermissions: string[];
}>();

const emit = defineEmits<{
  (e: "update:visible", value: boolean): void;
  (e: "submit", data: {
    code: string; name: string; description: string; permissions: string[];
  }): void;
}>();

const formCode = ref("");
const formName = ref("");
const formDescription = ref("");
const formPermissions = ref<string[]>([]);
const codeError = ref("");

watch(
  () => props.visible,
  (v) => {
    if (v) {
      formCode.value = props.initialCode;
      formName.value = props.initialName;
      formDescription.value = props.initialDescription;
      formPermissions.value = [...props.initialPermissions];
      codeError.value = "";
    }
  },
);

function handleClose() {
  emit("update:visible", false);
}

function handleSubmit() {
  if (!formCode.value.trim() || !formName.value.trim()) {
    return;
  }
  if (!props.isEdit && !/^[a-z_][a-z0-9_]*$/.test(formCode.value)) {
    codeError.value = "Code 只能包含小写字母、数字和下划线";
    return;
  }
  emit("submit", {
    code: formCode.value.trim(),
    name: formName.value.trim(),
    description: formDescription.value.trim() || "",
    permissions: [...formPermissions.value],
  });
}
</script>

<template>
  <el-dialog
    :model-value="visible"
    :title="isEdit ? '编辑角色' : '新建角色'"
    width="520px"
    @update:model-value="emit('update:visible', $event)"
  >
    <el-form label-position="top">
      <el-form-item label="角色 Code" :error="codeError">
        <el-input
          v-model="formCode"
          :disabled="isEdit"
          placeholder="如：material-operator"
        />
      </el-form-item>
      <el-form-item label="角色名称">
        <el-input v-model="formName" placeholder="如：材料管理员" />
      </el-form-item>
      <el-form-item label="描述（选填）">
        <el-input
          v-model="formDescription"
          type="textarea"
          :rows="2"
          placeholder="简要说明该角色的职责"
        />
      </el-form-item>
      <el-form-item label="权限点">
        <PermissionPicker v-model="formPermissions" />
      </el-form-item>
    </el-form>
    <template #footer>
      <el-button @click="handleClose">取消</el-button>
      <el-button type="primary" @click="handleSubmit">
        {{ isEdit ? "保存" : "创建" }}
      </el-button>
    </template>
  </el-dialog>
</template>
