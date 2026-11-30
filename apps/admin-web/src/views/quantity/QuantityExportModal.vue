<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { ElMessage } from "element-plus";
import { getErrorMessage } from "../../api/client";
import { downloadQuantityExport, getQuantitySheet } from "../../api/quantity";
import type { QuantityOperationVersion, QuantitySheetDetail } from "../../quantity/quantity.types";
import { useIdentityStore } from "../../stores/identity";

type QuantityModelVersion = QuantitySheetDetail["model_versions"][number];

const props = defineProps<{
  visible: boolean;
  sheetId: string;
  sheetName?: string;
  projectCode?: string;
  defaultOperationVersionId?: string;
  modelVersions?: QuantityModelVersion[];
  operationVersions?: QuantityOperationVersion[];
}>();

const emit = defineEmits<{
  "update:visible": [value: boolean];
}>();

const identity = useIdentityStore();
const canReadPrices = computed(
  () =>
    identity.hasPermission("quantity:price:read")
    && (identity.roles.length === 0 || identity.roles.includes("project-ops")),
);

const loadingVersions = ref(false);
const exporting = ref(false);
const errorMessage = ref("");
const loadedModels = ref<QuantityModelVersion[]>([]);
const loadedOperations = ref<QuantityOperationVersion[]>([]);
const selectedVersionId = ref("");
const format = ref<"excel" | "pdf">("excel");
const template = ref<"detailed" | "simple">("detailed");
const includePrices = ref(false);

const effectiveModels = computed(() =>
  props.modelVersions?.length ? props.modelVersions : loadedModels.value,
);
const effectiveOperations = computed(() =>
  props.operationVersions?.length ? props.operationVersions : loadedOperations.value,
);

const versionGroups = computed(() =>
  effectiveModels.value
    .map((model) => ({
      model,
      operations: effectiveOperations.value
        .filter((operation) => operation.model_version_id === model.id)
        .sort((a, b) => b.version_no - a.version_no),
    }))
    .filter((group) => group.operations.length > 0)
    .sort((a, b) => b.model.version_no - a.model.version_no),
);

function versionStatusLabel(status: string): string {
  return status === "draft" ? "草稿" : "已发布";
}

function pickDefaultVersion(): void {
  if (
    props.defaultOperationVersionId
    && effectiveOperations.value.some((item) => item.id === props.defaultOperationVersionId)
  ) {
    selectedVersionId.value = props.defaultOperationVersionId;
    return;
  }
  const latest = versionGroups.value[0]?.operations[0];
  selectedVersionId.value = latest?.id ?? "";
}

async function prepareVersions(): Promise<void> {
  errorMessage.value = "";
  format.value = "excel";
  template.value = "detailed";
  includePrices.value = false;
  if (props.modelVersions?.length && props.operationVersions?.length) {
    pickDefaultVersion();
    return;
  }
  if (!props.sheetId) return;
  loadingVersions.value = true;
  try {
    const detail = await getQuantitySheet(props.sheetId);
    loadedModels.value = detail.model_versions ?? [];
    loadedOperations.value = detail.operation_versions ?? [];
    pickDefaultVersion();
  } catch (error) {
    errorMessage.value = getErrorMessage(error, "加载算量版本失败");
    loadedModels.value = [];
    loadedOperations.value = [];
    selectedVersionId.value = "";
  } finally {
    loadingVersions.value = false;
  }
}

watch(
  () => [props.visible, props.sheetId] as const,
  ([visible]) => {
    if (visible) {
      void prepareVersions();
    }
  },
);

function close(): void {
  if (exporting.value) return;
  emit("update:visible", false);
}

function triggerBrowserDownload(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  document.body.removeChild(link);
  URL.revokeObjectURL(url);
}

async function confirmExport(): Promise<void> {
  if (exporting.value || !selectedVersionId.value || !props.sheetId) return;
  errorMessage.value = "";
  exporting.value = true;
  try {
    const { blob, filename } = await downloadQuantityExport(props.sheetId, {
      operation_version_id: selectedVersionId.value,
      format: format.value,
      template: template.value,
      include_prices: canReadPrices.value && includePrices.value,
    });
    const fallbackExt = format.value === "excel" ? "xlsx" : "pdf";
    const fallbackName = `${props.projectCode || "quantity-export"}.${fallbackExt}`;
    triggerBrowserDownload(blob, filename || fallbackName);
    ElMessage.success("算量单导出成功");
    emit("update:visible", false);
  } catch (error) {
    errorMessage.value = getErrorMessage(error, "导出失败");
  } finally {
    exporting.value = false;
  }
}
</script>

<template>
  <el-dialog
    :model-value="visible"
    title="导出算量单"
    width="480px"
    :close-on-click-modal="!exporting"
    @update:model-value="emit('update:visible', $event)"
  >
    <el-alert
      v-if="errorMessage"
      :title="errorMessage"
      type="error"
      show-icon
      :closable="false"
      class="export-error"
    />

    <div v-if="projectCode || sheetName" class="export-target">
      <span v-if="projectCode" class="code-text">{{ projectCode }}</span>
      <span v-if="sheetName" class="target-name">{{ sheetName }}</span>
    </div>

    <el-form v-loading="loadingVersions" label-position="top">
      <el-form-item label="选择导出版本" required>
        <el-select
          v-model="selectedVersionId"
          placeholder="暂无可导出的运营版本"
          :disabled="versionGroups.length === 0"
          style="width: 100%"
          data-field="export-version"
        >
          <el-option-group
            v-for="group in versionGroups"
            :key="group.model.id"
            :label="`模型 V${group.model.version_no}`"
          >
            <el-option
              v-for="version in group.operations"
              :key="version.id"
              :value="version.id"
              :label="`模型 V${group.model.version_no} · 运营 V${version.version_no}（${versionStatusLabel(version.status)}）`"
            />
          </el-option-group>
        </el-select>
      </el-form-item>

      <el-form-item label="导出格式">
        <el-radio-group v-model="format">
          <el-radio value="excel">Excel (.xlsx)</el-radio>
          <el-radio value="pdf">PDF (.pdf)</el-radio>
        </el-radio-group>
      </el-form-item>

      <el-form-item label="导出模板">
        <el-radio-group v-model="template">
          <el-radio value="detailed">明细模板</el-radio>
          <el-radio value="simple">简洁模板</el-radio>
        </el-radio-group>
      </el-form-item>

      <el-form-item label="价格选项">
        <el-checkbox v-if="canReadPrices" v-model="includePrices">包含价格</el-checkbox>
        <span v-else class="price-hint">当前账号无价格查看权限，将导出不含价格的清单。</span>
      </el-form-item>
    </el-form>

    <template #footer>
      <el-button :disabled="exporting" @click="close">取消</el-button>
      <el-button
        type="primary"
        :loading="exporting"
        :disabled="!selectedVersionId || loadingVersions"
        data-action="confirm-export"
        @click="confirmExport"
      >
        确认导出
      </el-button>
    </template>
  </el-dialog>
</template>

<style scoped>
.export-error {
  margin-bottom: 14px;
}

.export-target {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 14px;
  padding: 8px 12px;
  border-radius: 6px;
  background: var(--color-bg-subtle);
}

.target-name {
  color: var(--color-text-heading);
  font-weight: var(--font-weight-title);
}

.price-hint {
  color: var(--color-text-muted);
  font-size: var(--font-size-caption);
}
</style>
