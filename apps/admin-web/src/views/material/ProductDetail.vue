<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import { useRoute } from "vue-router";
import { useMaterialStore } from "../../stores/material";
import type { ProductItem } from "../../api/material";

const route = useRoute();
const store = useMaterialStore();
const activeTab = ref("产品详情");

const product = computed(() => store.currentProduct);
const visibleSpecs = computed(() => product.value?.specs ?? []);

function fallbackImage(item: ProductItem) {
  return item.image_url?.startsWith("data:image") ? item.image_url : `data:image/svg+xml;utf8,${encodeURIComponent(`
    <svg xmlns="http://www.w3.org/2000/svg" width="720" height="540" viewBox="0 0 720 540">
      <rect width="720" height="540" rx="20" fill="#f8fafc"/>
      <rect x="96" y="112" width="528" height="280" rx="24" fill="#eef2f7"/>
      <text x="360" y="460" text-anchor="middle" font-family="Arial, sans-serif" font-size="30" font-weight="700" fill="#6b7280">${item.model || item.code}</text>
    </svg>
  `)}`;
}

function handleImageError(event: Event, item: ProductItem) {
  const image = event.currentTarget as HTMLImageElement;
  image.src = fallbackImage(item);
}

onMounted(async () => {
  const id = route.params.id;
  if (typeof id === "string") await store.loadProduct(id);
});
</script>

<template>
  <div class="product-detail-page" v-loading="store.productDetailLoading">
    <el-alert
      v-if="store.error"
      :title="store.error"
      type="error"
      show-icon
      @close="store.clearError()"
    />

    <template v-if="product">
      <section class="content-panel product-detail-hero">
        <div class="gallery-column">
          <div class="hero-image">
            <img
              :src="product.image_url || fallbackImage(product)"
              :alt="product.name"
              @error="handleImageError($event, product)"
            />
          </div>
          <button class="thumb active">
            <img
              :src="product.image_url || fallbackImage(product)"
              :alt="product.name"
              @error="handleImageError($event, product)"
            />
          </button>
        </div>

        <div class="summary-column">
          <div class="title-line">
            <div>
              <div class="tag-row">
                <span v-for="tag in product.tags.slice(0, 3)" :key="tag" class="product-tag">
                  {{ tag }}
                </span>
              </div>
              <h1>{{ product.name }}</h1>
            </div>
            <div class="price-block">
              <span>集采价</span>
              <strong>￥ {{ product.price || "--" }}</strong>
              <small>{{ product.unit || "套" }}</small>
            </div>
          </div>

          <div class="level-block">
            <span>材料档次</span>
            <strong>{{ product.material_level || "SABCD" }}</strong>
          </div>

          <div class="spec-card">
            <div v-for="item in visibleSpecs" :key="item.label" class="spec-item">
              <span>{{ item.label }}</span>
              <strong>{{ item.value }}</strong>
            </div>
            <div class="usage-row">
              <div>
                <span>使用量</span>
                <strong>{{ product.usage_count ?? 0 }}套</strong>
              </div>
              <div>
                <span>同项目档次使用率</span>
                <strong>{{ product.usage_rate || "--" }}</strong>
              </div>
            </div>
          </div>
        </div>

        <div class="detail-media">
          <img
            :src="product.detail_image_url || product.image_url || fallbackImage(product)"
            :alt="`${product.name}详情图`"
            @error="handleImageError($event, product)"
          />
        </div>
      </section>

      <section class="content-panel detail-tabs-panel">
        <div class="detail-tabs-inner">
          <div class="detail-tabs">
            <button
              v-for="section in product.detail_sections"
              :key="section.title"
              :class="{ active: activeTab === section.title }"
              @click="activeTab = section.title"
            >
              {{ section.title }}
            </button>
          </div>
        </div>
        <article
          v-for="section in product.detail_sections"
          v-show="activeTab === section.title"
          :key="section.title"
          class="detail-section"
        >
          <div class="detail-section-body">
            <div class="detail-copy">
              <h2>{{ section.title }}</h2>
              <p>{{ section.content }}</p>
            </div>
            <div v-if="section.title === '产品详情'" class="detail-image-card">
              <div class="detail-image-frame">
                <img
                  :src="product.detail_image_url || product.image_url || fallbackImage(product)"
                  :alt="section.title"
                  @error="handleImageError($event, product)"
                />
              </div>
            </div>
          </div>
        </article>
      </section>
    </template>

    <el-empty v-else-if="!store.productDetailLoading" description="未找到产品" />
  </div>
</template>

<style scoped>
.product-detail-page {
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.product-detail-hero {
  display: grid;
  grid-template-columns: 360px minmax(420px, 1fr) 490px;
  gap: 28px;
  align-items: start;
}

.gallery-column {
  display: grid;
  gap: 14px;
}

.hero-image {
  display: grid;
  place-items: center;
  aspect-ratio: 1 / 1;
  overflow: hidden;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-card);
  background: var(--color-bg-page);
}

.hero-image img,
.thumb img,
.detail-media img,
.detail-image-frame img {
  width: 100%;
  height: 100%;
  object-fit: contain;
}

.thumb {
  display: grid;
  place-items: center;
  width: 78px;
  height: 78px;
  overflow: hidden;
  border: 1px solid var(--color-primary);
  border-radius: var(--radius-button);
  background: #fff;
  cursor: pointer;
}

.summary-column {
  min-width: 0;
}

.title-line {
  display: flex;
  align-items: start;
  justify-content: space-between;
  gap: 20px;
}

.tag-row {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin-bottom: 8px;
}

.product-tag {
  padding: 4px 7px;
  border-radius: var(--radius-tag);
  color: var(--color-primary);
  background: var(--color-primary-light);
  font-size: var(--font-size-caption);
  font-weight: 700;
}

h1 {
  margin: 0;
  color: var(--color-text-heading);
  font-size: 18px;
  font-weight: 800;
  line-height: 1.45;
}

.price-block {
  min-width: 110px;
  text-align: right;
}

.price-block span,
.price-block small,
.level-block span,
.spec-item span,
.usage-row span {
  color: var(--color-text-muted);
  font-size: var(--font-size-caption);
}

.price-block strong {
  display: block;
  margin-top: 4px;
  color: var(--color-primary);
  font-size: 28px;
  font-weight: 800;
  line-height: 1.1;
}

.level-block {
  margin-top: 24px;
}

.level-block strong {
  display: block;
  margin-top: 8px;
  color: var(--color-primary);
  font-size: 28px;
  font-weight: 800;
  letter-spacing: 0;
}

.spec-card {
  margin-top: 34px;
  padding: 14px;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-card);
  background: var(--color-bg-page);
}

.spec-card {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 10px 24px;
}

.spec-item {
  display: grid;
  gap: 3px;
}

.spec-item strong,
.usage-row strong {
  color: var(--color-text-heading);
  font-size: var(--font-size-caption);
  font-weight: 700;
}

.usage-row {
  grid-column: 1 / -1;
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 24px;
  margin-top: 8px;
  padding-top: 12px;
  border-top: 1px solid var(--color-border);
}

.usage-row strong {
  display: block;
  margin-top: 4px;
  color: var(--color-primary);
  font-size: 15px;
}

.detail-media {
  display: grid;
  place-items: center;
  min-height: 520px;
  overflow: hidden;
  border-radius: var(--radius-card);
  background: #000;
  box-shadow: 0 18px 38px rgb(15 23 42 / 12%);
}

.detail-media img {
  background: #000;
}

.detail-tabs-panel {
  padding: 0;
  overflow: hidden;
}

.detail-tabs-inner {
  padding: 0 24px;
  border-bottom: 1px solid var(--color-border);
}

.detail-tabs {
  display: flex;
  gap: 28px;
  min-height: 58px;
  align-items: flex-end;
}

.detail-tabs button {
  padding: 0 0 14px;
  border: 0;
  border-bottom: 2px solid transparent;
  color: var(--color-text-muted);
  background: transparent;
  font-size: 15px;
  font-weight: 700;
  cursor: pointer;
}

.detail-tabs button.active {
  color: var(--color-primary);
  border-bottom-color: var(--color-primary);
}

.detail-section {
  padding: 28px 24px 30px;
}

.detail-section-body {
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(320px, 520px);
  gap: 32px;
  align-items: start;
}

.detail-copy {
  min-width: 0;
}

.detail-section h2 {
  margin: 0 0 8px;
  color: var(--color-text-heading);
  font-size: 18px;
}

.detail-section p {
  margin: 0;
  max-width: 720px;
  color: var(--color-text-secondary);
  line-height: 1.7;
}

.detail-image-card {
  display: grid;
  place-items: center;
  width: 100%;
  max-width: 520px;
  margin-left: auto;
}

.detail-image-frame {
  display: grid;
  place-items: center;
  width: 100%;
  aspect-ratio: 4 / 3;
  overflow: hidden;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-card);
  background: var(--color-bg-page);
}

@media (max-width: 1500px) {
  .product-detail-hero {
    grid-template-columns: 320px minmax(380px, 1fr);
  }

  .detail-media {
    grid-column: 1 / -1;
    min-height: 420px;
  }
}

@media (max-width: 980px) {
  .detail-section-body {
    grid-template-columns: 1fr;
  }

  .detail-image-card {
    max-width: 560px;
    margin-left: 0;
  }
}
</style>
