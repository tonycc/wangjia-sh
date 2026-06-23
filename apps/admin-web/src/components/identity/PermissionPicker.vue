<script setup lang="ts">
import { computed } from "vue";

interface PermissionGroup {
  label: string;
  codes: string[];
}

const PERMISSION_GROUPS: PermissionGroup[] = [
  {
    label: "材料库",
    codes: ["material:read", "material:write", "material:price:write"],
  },
  {
    label: "智能算量",
    codes: ["quantity:read", "quantity:write", "quantity:price:read", "quantity:export", "quantity:ingest"],
  },
  {
    label: "数据看板",
    codes: ["analytics:dashboard:read"],
  },
];

const PERMISSION_LABELS: Record<string, string> = {
  "material:read": "材料读取",
  "material:write": "材料编辑",
  "material:price:write": "价格管理",
  "quantity:read": "算量查看",
  "quantity:write": "算量编辑",
  "quantity:price:read": "查看价格",
  "quantity:export": "算量导出",
  "quantity:ingest": "SU 数据推送",
  "analytics:dashboard:read": "看板查看",
};

const props = defineProps<{
  modelValue: string[];
}>();

const emit = defineEmits<{
  (e: "update:modelValue", value: string[]): void;
}>();

const selectedSet = computed(() => new Set(props.modelValue));

function toggle(code: string) {
  const next = new Set(selectedSet.value);
  if (next.has(code)) {
    next.delete(code);
  } else {
    next.add(code);
  }
  emit("update:modelValue", [...next]);
}

const allCodes = computed(() =>
  PERMISSION_GROUPS.flatMap((g) => g.codes)
);

function selectAll() {
  emit("update:modelValue", [...allCodes.value]);
}

function clearAll() {
  emit("update:modelValue", []);
}

const selectedCount = computed(() => props.modelValue.length);
</script>

<template>
  <div class="perm-picker">
    <div class="perm-toolbar">
      <span class="perm-count">已选 {{ selectedCount }} 项</span>
      <div>
        <el-button size="small" text @click="selectAll">全选</el-button>
        <el-button size="small" text @click="clearAll">清空</el-button>
      </div>
    </div>
    <div v-for="group in PERMISSION_GROUPS" :key="group.label" class="perm-group">
      <div class="perm-group-label">{{ group.label }}</div>
      <el-checkbox-group :model-value="props.modelValue" class="perm-checks">
        <el-checkbox
          v-for="code in group.codes"
          :key="code"
          :label="code"
          :value="code"
          @change="toggle(code)"
        >
          {{ PERMISSION_LABELS[code] || code }}
        </el-checkbox>
      </el-checkbox-group>
    </div>
  </div>
</template>

<style scoped>
.perm-picker {
  border: 1px solid #dde5d9;
  border-radius: 6px;
  padding: 16px;
}
.perm-toolbar {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 12px;
}
.perm-count {
  font-size: 13px;
  color: #667166;
}
.perm-group {
  margin-bottom: 12px;
}
.perm-group:last-child {
  margin-bottom: 0;
}
.perm-group-label {
  font-size: 12px;
  font-weight: 600;
  color: #667166;
  margin-bottom: 6px;
  text-transform: uppercase;
}
.perm-checks {
  display: flex;
  flex-wrap: wrap;
  gap: 4px 16px;
}
</style>
