<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import { useRoute } from "vue-router";
import type { SkuItem } from "../../api/material";
import { useMaterialStore } from "../../stores/material";

const route = useRoute();
const store = useMaterialStore();
const product = computed(() => store.currentProduct);
const skus = ref<SkuItem[]>([]);
const skusLoading = ref(false);
// 单 SKU 产品不暴露 SKU 维度:规格/单位折叠进基础信息;多 SKU 才展示 SKU 列表
const singleSku = computed(() => (skus.value.length === 1 ? skus.value[0] : null));

const UNIT_LABELS: Record<string, string> = {
  piece: "件",
  set: "套",
  m: "米",
  m2: "平方米",
  box: "箱",
};

function unitLabel(unit?: string | null) {
  if (!unit) return "—";
  return UNIT_LABELS[unit] ?? unit;
}

const categoryPath = computed(() => {
  if (!product.value) return "—";
  // 导入的产品允许暂未维护类目
  if (!product.value.category_id) return "未设置";
  for (const parent of store.categoryTree) {
    const child = parent.children.find((category) => category.id === product.value?.category_id);
    if (child) return `${parent.name} / ${child.name}`;
  }
  return "—";
});

const brandName = computed(
  () => {
    if (!product.value?.brand_id) return "未设置品牌";
    return store.brands.find((brand) => brand.id === product.value?.brand_id)?.name ?? "—";
  },
);

function formatTime(value?: string | null) {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "—";
  const parts = new Intl.DateTimeFormat("zh-CN", {
    timeZone: "Asia/Shanghai",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    hourCycle: "h23",
  }).formatToParts(date);
  const get = (type: Intl.DateTimeFormatPartTypes) => parts.find((part) => part.type === type)?.value ?? "";
  return `${get("year")}-${get("month")}-${get("day")} ${get("hour")}:${get("minute")}`;
}

onMounted(async () => {
  const id = route.params.id;
  if (typeof id !== "string") return;
  skusLoading.value = true;
  try {
    await Promise.all([
      store.loadCategories(),
      store.loadBrands(),
      store.loadProduct(id),
      // 型号规格保存在 SKU 上,详情页需要单独加载 SKU 列表
      store.listProductSkus(id)
        .then((result) => { skus.value = result; })
        .catch(() => { skus.value = []; }),
    ]);
  } finally {
    skusLoading.value = false;
  }
});
</script>

<template>
  <div class="ops-page" v-loading="store.productDetailLoading">
    <el-alert
      v-if="store.error"
      :title="store.error"
      type="error"
      show-icon
      @close="store.clearError()"
    />

    <template v-if="product">
      <section class="content-panel detail-heading">
        <div>
          <div class="heading-tags">
            <el-tag :type="product.status === 'active' ? 'success' : 'info'" size="small">
              {{ product.status === "active" ? "启用" : "已停用" }}
            </el-tag>
            <el-tag v-for="tag in product.tags" :key="tag.id" size="small">{{ tag.name }}</el-tag>
          </div>
          <h1>{{ product.name }}</h1>
          <p>{{ product.description || "暂无产品说明" }}</p>
        </div>
        <span class="code-text">{{ product.code }}</span>
      </section>

      <section class="content-panel">
        <h2>基础信息</h2>
        <el-descriptions :column="2" border>
          <el-descriptions-item label="产品编号">{{ product.code }}</el-descriptions-item>
          <el-descriptions-item label="产品名称">{{ product.name }}</el-descriptions-item>
          <el-descriptions-item label="所属类目">{{ categoryPath }}</el-descriptions-item>
          <el-descriptions-item label="所属品牌">{{ brandName }}</el-descriptions-item>
          <el-descriptions-item label="是否交付标准">
            {{ product.is_delivery_standard === null ? "未设置" : product.is_delivery_standard ? "是" : "否" }}
          </el-descriptions-item>
          <el-descriptions-item label="是否集采">
            {{ product.is_centralized === null ? "未设置" : product.is_centralized ? "是" : "否" }}
          </el-descriptions-item>
          <el-descriptions-item v-if="singleSku" label="型号规格">
            {{ singleSku.spec || "—" }}
          </el-descriptions-item>
          <el-descriptions-item v-if="singleSku" label="单位">
            {{ unitLabel(singleSku.unit) }}
          </el-descriptions-item>
          <el-descriptions-item label="备注">{{ product.remark || "—" }}</el-descriptions-item>
          <el-descriptions-item label="创建时间">{{ formatTime(product.created_at) }}</el-descriptions-item>
          <el-descriptions-item label="更新时间">{{ formatTime(product.updated_at) }}</el-descriptions-item>
        </el-descriptions>
      </section>

      <section v-if="skus.length > 1" class="content-panel">
        <h2>SKU 列表</h2>
        <el-table
          :data="skus"
          v-loading="skusLoading"
          class="data-table"
          empty-text="暂无 SKU"
          row-key="id"
        >
          <el-table-column label="SKU 编码" min-width="170">
            <template #default="{ row }"><span class="code-text">{{ row.code }}</span></template>
          </el-table-column>
          <el-table-column prop="name" label="SKU 名称" min-width="200" />
          <el-table-column label="型号规格" min-width="180" show-overflow-tooltip>
            <template #default="{ row }">{{ row.spec || "—" }}</template>
          </el-table-column>
          <el-table-column label="单位" width="90">
            <template #default="{ row }">{{ unitLabel(row.unit) }}</template>
          </el-table-column>
          <el-table-column label="状态" width="90">
            <template #default="{ row }">{{ row.status === "active" ? "启用" : "已停用" }}</template>
          </el-table-column>
        </el-table>
      </section>

      <section class="content-panel">
        <h2>产品标签</h2>
        <div v-if="product.tags.length" class="tag-list">
          <el-tag v-for="tag in product.tags" :key="tag.id">{{ tag.name }}</el-tag>
        </div>
        <el-empty v-else description="该产品暂未配置标签" />
      </section>
    </template>

    <el-empty v-else-if="!store.productDetailLoading && !store.error" description="未找到产品" />
  </div>
</template>

<style scoped>
.detail-heading {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 24px;
}

.detail-heading h1,
.detail-heading p,
h2 {
  margin: 0;
}

.detail-heading h1 {
  margin-top: 10px;
  color: var(--color-text-heading);
  font-size: 22px;
}

.detail-heading p {
  margin-top: 8px;
  color: var(--color-text-muted);
}

.heading-tags,
.tag-list {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}

h2 {
  margin-bottom: 16px;
  color: var(--color-text-heading);
  font-size: var(--font-size-title);
}
</style>
