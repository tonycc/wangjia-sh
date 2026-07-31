<script setup lang="ts">
import { computed, onMounted } from "vue";
import { useRoute } from "vue-router";
import { useMaterialStore } from "../../stores/material";

const route = useRoute();
const store = useMaterialStore();
const product = computed(() => store.currentProduct);

const categoryPath = computed(() => {
  if (!product.value) return "—";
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
  return new Intl.DateTimeFormat("zh-CN", {
    dateStyle: "medium",
    timeStyle: "short",
  }).format(new Date(value));
}

onMounted(async () => {
  const id = route.params.id;
  await Promise.all([store.loadCategories(), store.loadBrands()]);
  if (typeof id === "string") await store.loadProduct(id);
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
          <el-descriptions-item label="产品 Code">{{ product.code }}</el-descriptions-item>
          <el-descriptions-item label="产品名称">{{ product.name }}</el-descriptions-item>
          <el-descriptions-item label="所属类目">{{ categoryPath }}</el-descriptions-item>
          <el-descriptions-item label="所属品牌">{{ brandName }}</el-descriptions-item>
          <el-descriptions-item label="创建时间">{{ formatTime(product.created_at) }}</el-descriptions-item>
          <el-descriptions-item label="更新时间">{{ formatTime(product.updated_at) }}</el-descriptions-item>
        </el-descriptions>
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
