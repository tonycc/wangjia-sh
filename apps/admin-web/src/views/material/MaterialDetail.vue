<script setup lang="ts">
import { onMounted } from "vue";
import { useRoute, useRouter } from "vue-router";
import { useMaterialStore } from "../../stores/material";
import { getErrorMessage } from "../../api/client";

const route = useRoute();
const router = useRouter();
const store = useMaterialStore();

const skuId = route.params.id as string;

function categoryPathText(paths: { name: string }[]): string {
  return paths.map((p) => p.name).join(" / ") || "-";
}

function formatPrice(amount: string, currency: string): string {
  return `${currency} ${amount}`;
}

function goBack() {
  router.push("/supply/materials/list");
}

onMounted(async () => {
  try {
    await store.loadDetail(skuId);
  } catch (err) {
    // error already handled in store
  }
});
</script>

<template>
  <div class="material-detail-page">
    <el-breadcrumb separator="/">
      <el-breadcrumb-item :to="{ path: '/supply/materials/list' }">材料库</el-breadcrumb-item>
      <el-breadcrumb-item>SKU 详情</el-breadcrumb-item>
    </el-breadcrumb>

    <el-alert
      v-if="store.error"
      :title="store.error"
      type="error"
      show-icon
      @close="store.clearError()"
    />

    <div v-loading="store.detailLoading">
      <template v-if="store.currentSku">
        <!-- SKU Info -->
        <div class="content-panel">
          <h3 class="panel-title">SKU 信息</h3>
          <div class="info-grid">
            <div class="info-item">
              <span class="info-label">编号</span>
              <span class="code-text">{{ store.currentSku.code }}</span>
            </div>
            <div class="info-item">
              <span class="info-label">名称</span>
              <span>{{ store.currentSku.name }}</span>
            </div>
            <div class="info-item">
              <span class="info-label">规格</span>
              <span>{{ store.currentSku.spec || "-" }}</span>
            </div>
            <div class="info-item">
              <span class="info-label">单位</span>
              <span>{{ store.currentSku.unit }}</span>
            </div>
            <div class="info-item">
              <span class="info-label">状态</span>
              <span>
                <el-tag v-if="store.currentSku.status === 'active'" type="success" size="small">启用</el-tag>
                <el-tag v-else-if="store.currentSku.status === 'inactive'" type="info" size="small">停用</el-tag>
                <el-tag v-else size="small">{{ store.currentSku.status }}</el-tag>
              </span>
            </div>
          </div>
        </div>

        <!-- Product Info -->
        <div class="content-panel">
          <h3 class="panel-title">产品信息</h3>
          <div class="info-grid">
            <div class="info-item">
              <span class="info-label">产品编号</span>
              <span class="code-text">{{ store.currentSku.product.code }}</span>
            </div>
            <div class="info-item">
              <span class="info-label">产品名称</span>
              <span>{{ store.currentSku.product.name }}</span>
            </div>
            <div class="info-item">
              <span class="info-label">产品状态</span>
              <span>
                <el-tag v-if="store.currentSku.product.status === 'active'" type="success" size="small">启用</el-tag>
                <el-tag v-else size="small">{{ store.currentSku.product.status }}</el-tag>
              </span>
            </div>
          </div>
        </div>

        <!-- Brand Info -->
        <div class="content-panel">
          <h3 class="panel-title">品牌信息</h3>
          <div class="info-grid">
            <div class="info-item">
              <span class="info-label">品牌编号</span>
              <span class="code-text">{{ store.currentSku.brand.code }}</span>
            </div>
            <div class="info-item">
              <span class="info-label">品牌名称</span>
              <span>{{ store.currentSku.brand.name }}</span>
            </div>
          </div>
        </div>

        <!-- Category Path -->
        <div class="content-panel">
          <h3 class="panel-title">类目路径</h3>
          <p class="category-path">{{ categoryPathText(store.currentSku.category_path) }}</p>
        </div>

        <!-- Current Price -->
        <div class="content-panel">
          <h3 class="panel-title">当前价格</h3>
          <div v-if="store.currentSku.current_price" class="current-price">
            <span class="price-amount">
              {{ formatPrice(store.currentSku.current_price.amount, store.currentSku.current_price.currency) }}
            </span>
          </div>
          <p v-else class="muted">暂无生效价</p>
        </div>

        <!-- Price History -->
        <div class="content-panel">
          <h3 class="panel-title">价格历史</h3>
          <el-table
            v-if="store.currentSku.price_history.length > 0"
            :data="store.currentSku.price_history"
            style="width: 100%"
          >
            <el-table-column label="价格" width="160">
              <template #default="{ row }">
                {{ formatPrice(row.amount, row.currency) }}
              </template>
            </el-table-column>
            <el-table-column prop="price_list_id" label="价目表 ID" width="200" />
          </el-table>
          <p v-else class="muted">暂无价格历史</p>
        </div>
      </template>

      <div v-else-if="!store.detailLoading" class="content-panel">
        <p class="muted">未找到该 SKU 信息</p>
      </div>
    </div>

    <div class="back-wrap">
      <el-button @click="goBack">返回材料列表</el-button>
    </div>
  </div>
</template>

<style scoped>
.material-detail-page {
  display: flex;
  flex-direction: column;
  gap: 18px;
}
.info-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 14px;
}
.info-item {
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.info-label {
  font-size: 12px;
  color: #667166;
  font-weight: 600;
  text-transform: uppercase;
  letter-spacing: 0.5px;
}
.category-path {
  font-size: 14px;
  color: #202722;
}
.current-price .price-amount {
  font-size: 24px;
  font-weight: 700;
  color: #1f6f52;
}
.back-wrap {
  margin-top: 8px;
}
</style>
