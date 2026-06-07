<script setup lang="ts">
import { ref, onMounted, watch } from "vue";
import { useRouter } from "vue-router";
import { useMaterialStore } from "../../stores/material";
import { getErrorMessage } from "../../api/client";

const router = useRouter();
const store = useMaterialStore();

const keyword = ref("");
const categoryId = ref("");
const brandId = ref("");
const status = ref("");
const minPrice = ref("");
const maxPrice = ref("");
const currentPage = ref(1);
const pageSize = ref(20);

const errorMsg = ref("");

async function doSearch() {
  errorMsg.value = "";
  try {
    await store.search({
      keyword: keyword.value || undefined,
      category_id: categoryId.value || undefined,
      brand_id: brandId.value || undefined,
      status: status.value || undefined,
      min_price: minPrice.value || undefined,
      max_price: maxPrice.value || undefined,
      page: currentPage.value,
      page_size: pageSize.value,
    });
  } catch (err) {
    errorMsg.value = getErrorMessage(err);
  }
}

function resetFilters() {
  keyword.value = "";
  categoryId.value = "";
  brandId.value = "";
  status.value = "";
  minPrice.value = "";
  maxPrice.value = "";
  currentPage.value = 1;
  doSearch();
}

function handlePageChange(page: number) {
  currentPage.value = page;
  doSearch();
}

function handlePageSizeChange(size: number) {
  pageSize.value = size;
  currentPage.value = 1;
  doSearch();
}

function goDetail(skuId: string) {
  router.push(`/supply/materials/detail/${encodeURIComponent(skuId)}`);
}

function categoryPathText(paths: { name: string }[]): string {
  return paths.map((p) => p.name).join(" / ") || "-";
}

function formatPrice(price: { amount: string; currency: string } | null): string {
  if (!price) return "暂无生效价";
  return `${price.currency} ${price.amount}`;
}

onMounted(() => {
  doSearch();
});
</script>

<template>
  <div class="material-list-page">
    <div class="ops-toolbar">
      <div>
        <h2 class="page-title">材料库</h2>
        <p class="page-subtitle">管理全部 SKU 材料价格与属性</p>
      </div>
    </div>

    <el-alert
      v-if="errorMsg"
      :title="errorMsg"
      type="error"
      show-icon
      @close="errorMsg = ''"
    />

    <div class="content-panel">
      <div class="filter-bar">
        <el-input
          v-model="keyword"
          placeholder="搜索名称 / 编号"
          clearable
          style="width: 200px"
          @keyup.enter="doSearch"
        />
        <el-select
          v-model="categoryId"
          placeholder="所有类目"
          clearable
          style="width: 160px"
          @change="doSearch"
        >
          <el-option label="所有类目" value="" />
        </el-select>
        <el-select
          v-model="brandId"
          placeholder="所有品牌"
          clearable
          style="width: 160px"
          @change="doSearch"
        >
          <el-option label="所有品牌" value="" />
        </el-select>
        <el-select
          v-model="status"
          placeholder="所有状态"
          clearable
          style="width: 130px"
          @change="doSearch"
        >
          <el-option label="启用" value="active" />
          <el-option label="停用" value="inactive" />
          <el-option label="草稿" value="draft" />
        </el-select>
        <el-input
          v-model="minPrice"
          placeholder="最低价"
          clearable
          style="width: 120px"
          @keyup.enter="doSearch"
        />
        <el-input
          v-model="maxPrice"
          placeholder="最高价"
          clearable
          style="width: 120px"
          @keyup.enter="doSearch"
        />
        <el-button type="primary" @click="doSearch">搜索</el-button>
        <el-button @click="resetFilters">重置</el-button>
      </div>
    </div>

    <div class="content-panel">
      <el-table
        :data="store.searchResults"
        v-loading="store.searchLoading"
        style="width: 100%"
        @row-click="(row: any) => goDetail(row.sku_id)"
      >
        <el-table-column prop="code" label="编号" width="140">
          <template #default="{ row }">
            <span class="code-text">{{ row.code }}</span>
          </template>
        </el-table-column>
        <el-table-column prop="name" label="名称" min-width="140" />
        <el-table-column prop="brand.name" label="品牌" width="120" />
        <el-table-column label="类目" min-width="160">
          <template #default="{ row }">
            {{ categoryPathText(row.category_path) }}
          </template>
        </el-table-column>
        <el-table-column label="规格" width="120">
          <template #default="{ row }">{{ row.spec || "-" }}</template>
        </el-table-column>
        <el-table-column prop="unit" label="单位" width="70" />
        <el-table-column label="当前价格" width="140">
          <template #default="{ row }">
            <span :class="{ 'muted': !row.current_price }">
              {{ formatPrice(row.current_price) }}
            </span>
          </template>
        </el-table-column>
        <el-table-column label="状态" width="90">
          <template #default="{ row }">
            <el-tag v-if="row.status === 'active'" type="success" size="small">启用</el-tag>
            <el-tag v-else-if="row.status === 'inactive'" type="info" size="small">停用</el-tag>
            <el-tag v-else size="small">{{ row.status }}</el-tag>
          </template>
        </el-table-column>
      </el-table>

      <div v-if="store.searchTotal > 0" class="pagination-wrap">
        <el-pagination
          :current-page="currentPage"
          :page-size="pageSize"
          :total="store.searchTotal"
          :page-sizes="[10, 20, 50]"
          layout="total, sizes, prev, pager, next"
          background
          @current-change="handlePageChange"
          @size-change="handlePageSizeChange"
        />
      </div>
    </div>
  </div>
</template>

<style scoped>
.material-list-page {
  display: flex;
  flex-direction: column;
  gap: 18px;
}
.pagination-wrap {
  margin-top: 18px;
  display: flex;
  justify-content: flex-end;
}
</style>
