<script setup lang="ts">
import { ref, watch } from "vue";
import { useRoute } from "vue-router";
import { useQuoteStore, type BomItemResponse } from "../../stores/quote";
import { getErrorMessage } from "../../api/client";

const props = defineProps<{
  visible: boolean;
  item: BomItemResponse | null;
}>();

const emit = defineEmits<{
  (e: "update:visible", v: boolean): void;
  (e: "saved"): void;
}>();

const route = useRoute();
const store = useQuoteStore();

const saving = ref(false);
const saveError = ref("");

const draftQuantity = ref("");
const draftNotes = ref("");

const quoteId = route.params.id as string;

watch(() => props.visible, (v) => {
  if (v && props.item) {
    saveError.value = "";
    const draft = store.bomDraft[props.item.id];
    draftQuantity.value = draft?.quantity ?? props.item.quantity;
    draftNotes.value = draft?.notes ?? props.item.notes ?? "";
  }
});

function syncDraft() {
  if (!props.item) return;
  store.bomDraft[props.item.id] = {
    quantity: draftQuantity.value,
    notes: draftNotes.value || null,
  };
}

function handleClose() {
  emit("update:visible", false);
}

async function handleSave() {
  if (!props.item) return;
  syncDraft();
  saving.value = true;
  saveError.value = "";
  try {
    await store.saveBomEdit(quoteId, props.item.id);
    emit("saved");
    emit("update:visible", false);
  } catch (err) {
    saveError.value = getErrorMessage(err);
  } finally {
    saving.value = false;
  }
}

function formatPrice(val: string | null | undefined): string {
  if (!val) return "-";
  return `¥ ${parseFloat(val).toFixed(2)}`;
}
</script>

<template>
  <el-dialog
    :model-value="visible"
    @update:model-value="emit('update:visible', $event)"
    title="编辑材料项"
    width="520px"
    :close-on-click-modal="false"
  >
    <div v-if="item" v-loading="saving">
      <el-alert
        v-if="saveError"
        :title="saveError"
        type="error"
        show-icon
        class="mb-16"
        @close="saveError = ''"
      />

      <!-- Read-only display fields -->
      <div class="readonly-grid">
        <div class="ro-item">
          <span class="ro-label">材料标签</span>
          <span class="ro-value">{{ item.material_tag }}</span>
        </div>
        <div class="ro-item">
          <span class="ro-label">单位</span>
          <span class="ro-value">{{ item.unit }}</span>
        </div>
        <div class="ro-item">
          <span class="ro-label">表面类型</span>
          <span class="ro-value">{{ item.surface_type }}</span>
        </div>
        <div class="ro-item">
          <span class="ro-label">映射 SKU</span>
          <span class="ro-value code-text">
            {{ item.sku_code_snapshot ? `${item.sku_code_snapshot} / ${item.sku_name_snapshot || '-'}` : "未映射" }}
          </span>
        </div>
        <div class="ro-item">
          <span class="ro-label">品牌</span>
          <span class="ro-value">{{ item.brand_name_snapshot || "-" }}</span>
        </div>
        <div class="ro-item">
          <span class="ro-label">当前单价</span>
          <span class="ro-value">{{ formatPrice(item.unit_price_snapshot) }}</span>
        </div>
      </div>

      <el-divider />

      <!-- Editable fields -->
      <el-form label-position="top">
        <el-form-item label="数量">
          <el-input
            v-model="draftQuantity"
            placeholder="输入数量"
            @input="syncDraft"
          />
        </el-form-item>
        <el-form-item label="备注">
          <el-input
            v-model="draftNotes"
            type="textarea"
            :rows="3"
            placeholder="备注信息"
            @input="syncDraft"
          />
        </el-form-item>
      </el-form>
    </div>

    <template #footer>
      <el-button @click="handleClose">取消</el-button>
      <el-button type="primary" :loading="saving" @click="handleSave">
        保存
      </el-button>
    </template>
  </el-dialog>
</template>

<style scoped>
.readonly-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(200px, 1fr));
  gap: 14px;
  margin-bottom: 8px;
}
.ro-item {
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.ro-label {
  font-size: 12px;
  color: #667166;
}
.ro-value {
  font-size: 14px;
  color: #202722;
}
.mb-16 {
  margin-bottom: 16px;
}
</style>
