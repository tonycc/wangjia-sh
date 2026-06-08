<script setup lang="ts">
import { ref, watch } from "vue";
import { useQuoteStore, type BomItemResponse } from "../../stores/quote";
import { useMaterialStore } from "../../stores/material";
import { getErrorMessage } from "../../api/client";
import { searchMaterials } from "../../api/material";
import type { MaterialSearchItem } from "../../api/material";

const props = defineProps<{
  visible: boolean;
  item: BomItemResponse | null;
  quoteId: string;
}>();

const emit = defineEmits<{
  (e: "update:visible", v: boolean): void;
  (e: "mapped"): void;
}>();

const store = useQuoteStore();
const materialStore = useMaterialStore();

const searchKeyword = ref("");
const selectedCategoryId = ref("");
const selectedBrandId = ref("");
const selectedSku = ref<MaterialSearchItem | null>(null);

// Local search state
const searchResults = ref<MaterialSearchItem[]>([]);
const searchTotal = ref(0);
const searchLoading = ref(false);

const saving = ref(false);
const saveError = ref("");
const hasSearched = ref(false);

// Load categories and brands on mount
async function loadFilters() {
  try {
    await Promise.all([
      materialStore.loadCategories(),
      materialStore.loadBrands(),
    ]);
  } catch {
    // ignore
  }
}

function flattenCategories(
  cats: { id: string; name: string; children: { id: string; name: string; children: unknown[] }[] }[],
): { id: string; name: string }[] {
  const result: { id: string; name: string }[] = [];
  for (const cat of cats) {
    result.push({ id: cat.id, name: cat.name });
    if (cat.children && cat.children.length > 0) {
      result.push(
        ...flattenCategories(
          cat.children as {
            id: string;
            name: string;
            children: never[];
          }[],
        ),
      );
    }
  }
  return result;
}

async function handleSearch() {
  hasSearched.value = true;
  searchLoading.value = true;
  try {
    const resp = await searchMaterials({
      keyword: searchKeyword.value || undefined,
      category_id: selectedCategoryId.value || undefined,
      brand_id: selectedBrandId.value || undefined,
      status: "active",
      page: 1,
      page_size: 50,
    });
    searchResults.value = resp.items;
    searchTotal.value = resp.total;
  } catch {
    searchResults.value = [];
    searchTotal.value = 0;
  } finally {
    searchLoading.value = false;
  }
}

function handleSelect(row: MaterialSearchItem) {
  selectedSku.value = row;
}

async function handleSave() {
  if (!selectedSku.value || !props.item) return;
  saving.value = true;
  saveError.value = "";
  try {
    await store.mapBomToSku(props.quoteId, props.item.id, selectedSku.value.sku_id);
    emit("mapped");
    emit("update:visible", false);
  } catch (err) {
    saveError.value = getErrorMessage(err);
  } finally {
    saving.value = false;
  }
}

function handleClose() {
  emit("update:visible", false);
}

watch(
  () => props.visible,
  (v) => {
    if (v) {
      searchKeyword.value = "";
      selectedCategoryId.value = "";
      selectedBrandId.value = "";
      selectedSku.value = null;
      saveError.value = "";
      hasSearched.value = false;
      searchResults.value = [];
      searchTotal.value = 0;
      loadFilters();
    }
  },
);

function formatPrice(val: { amount: string; currency: string } | null): string {
  if (!val) return "-";
  return `${val.currency === "CNY" ? "¥" : val.currency} ${val.amount}`;
}

function categoryPathLabel(path: { name: string }[]): string {
  if (!path || path.length === 0) return "-";
  return path.map((p) => p.name).join(" / ");
}
</script>

<template>
  <el-dialog
    :model-value="visible"
    @update:model-value="emit('update:visible', $event)"
    title="选择材料 SKU"
    width="720px"
    :close-on-click-modal="false"
  >
    <div v-loading="store.mappingLoading || saving">
      <el-alert
        v-if="saveError"
        :title="saveError"
        type="error"
        show-icon
        class="mb-16"
        @close="saveError = ''"
      />

      <!-- Current BomItem info -->
      <div v-if="item" class="current-item-info">
        <div class="ci-item">
          <span class="ci-label">材料标签</span>
          <span class="ci-value">{{ item.material_tag }}</span>
        </div>
        <div class="ci-item">
          <span class="ci-label">数量</span>
          <span class="ci-value">{{ item.quantity }} {{ item.unit }}</span>
        </div>
        <div class="ci-item">
          <span class="ci-label">表面类型</span>
          <span class="ci-value">{{ item.surface_type }}</span>
        </div>
      </div>

      <el-divider />

      <!-- Search bar -->
      <div class="search-bar">
        <el-input
          v-model="searchKeyword"
          placeholder="搜索材料关键词"
          clearable
          class="search-input"
          @keyup.enter="handleSearch"
        />
        <el-select
          v-model="selectedCategoryId"
          placeholder="选择类目"
          clearable
          class="filter-select"
        >
          <el-option
            v-for="cat in flattenCategories(materialStore.categoryTree)"
            :key="cat.id"
            :label="cat.name"
            :value="cat.id"
          />
        </el-select>
        <el-select
          v-model="selectedBrandId"
          placeholder="选择品牌"
          clearable
          class="filter-select"
        >
          <el-option
            v-for="brand in materialStore.brands"
            :key="brand.id"
            :label="brand.name"
            :value="brand.id"
          />
        </el-select>
        <el-button type="primary" :loading="searchLoading" @click="handleSearch">
          搜索
        </el-button>
      </div>

      <!-- Empty search hint -->
      <div v-if="!hasSearched" class="empty-hint">
        请输入关键词搜索材料
      </div>

      <!-- Search results -->
      <template v-if="hasSearched">
        <div v-if="searchResults.length === 0 && !materialStore.searchLoading" class="empty-hint">
          未找到匹配的材料
        </div>

        <el-table
          v-if="searchResults.length > 0"
          :data="searchResults"
          style="width: 100%"
          size="small"
          highlight-current-row
          @row-click="handleSelect"
        >
          <el-table-column label="" width="40">
            <template #default="{ row }">
              <el-radio
                :model-value="selectedSku?.sku_id"
                :value="row.sku_id"
                @change="handleSelect(row)"
              />
            </template>
          </el-table-column>
          <el-table-column prop="code" label="SKU 编码" width="130" />
          <el-table-column prop="name" label="名称" min-width="160" />
          <el-table-column label="品牌" width="90">
            <template #default="{ row }">
              {{ row.brand?.name ?? "-" }}
            </template>
          </el-table-column>
          <el-table-column label="类目" min-width="130">
            <template #default="{ row }">
              {{ categoryPathLabel(row.category_path) }}
            </template>
          </el-table-column>
          <el-table-column label="当前价格" width="110">
            <template #default="{ row }">
              {{ formatPrice(row.current_price) }}
            </template>
          </el-table-column>
        </el-table>

        <div v-if="searchTotal > 0" class="result-count">
          共 {{ searchTotal }} 条结果
        </div>
      </template>
    </div>

    <template #footer>
      <el-button @click="handleClose">取消</el-button>
      <el-button
        type="primary"
        :loading="saving"
        :disabled="!selectedSku"
        @click="handleSave"
      >
        确认映射
      </el-button>
    </template>
  </el-dialog>
</template>

<style scoped>
.current-item-info {
  display: flex;
  gap: 24px;
  flex-wrap: wrap;
}
.ci-item {
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.ci-label {
  font-size: 12px;
  color: #667166;
}
.ci-value {
  font-size: 14px;
  color: #202722;
  font-weight: 500;
}
.search-bar {
  display: flex;
  gap: 10px;
  margin-bottom: 14px;
  flex-wrap: wrap;
}
.search-input {
  flex: 1;
  min-width: 180px;
}
.filter-select {
  width: 150px;
}
.empty-hint {
  text-align: center;
  padding: 40px 0;
  color: #667166;
  font-size: 14px;
}
.result-count {
  text-align: right;
  margin-top: 8px;
  font-size: 12px;
  color: #667166;
}
.mb-16 {
  margin-bottom: 16px;
}
</style>
