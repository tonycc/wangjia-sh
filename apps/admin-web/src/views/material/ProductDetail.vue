<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import { useRoute } from "vue-router";
import { ElMessage, type UploadFile } from "element-plus";
import { Picture } from "@element-plus/icons-vue";
import { getErrorMessage } from "../../api/client";
import { useIdentityStore } from "../../stores/identity";
import type { SkuItem } from "../../api/material";
import { useMaterialStore } from "../../stores/material";

const APPROVAL_LABELS: Record<string, string> = {
  draft: "草稿",
  pending: "审核中",
  rejected: "已驳回",
  approved: "已下架",
};
const route = useRoute();
const store = useMaterialStore();
const identity = useIdentityStore();
const canWrite = computed(() => identity.hasAnyPermission(
  "material:product:manage",
  "material:write",
  "material:own:write",
));
const ownsCatalog = computed(
  () => identity.hasPermission("material:own:write") && !identity.hasPermission("material:write"),
);
// 审核中产品不可写；供应商不可修改已审核产品（与后端写入守卫一致）
const canEditImage = computed(() => {
  const approval = store.currentProduct?.approval_status ?? "approved";
  if (!canWrite.value || approval === "pending") return false;
  return !(approval === "approved" && ownsCatalog.value);
});
const imageUploading = ref(false);
const imageError = ref("");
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

async function uploadImage(upload: UploadFile) {
  const file = upload.raw;
  if (!file || !product.value || !canEditImage.value || imageUploading.value) return;
  imageError.value = "";
  if (!["image/png", "image/jpeg", "image/webp"].includes(file.type)) {
    imageError.value = "产品主图仅支持 PNG、JPEG 或 WebP，请重新选择图片。";
    return;
  }
  if (file.size > 10 * 1024 * 1024) {
    imageError.value = "产品主图不能超过 10 MB，请压缩图片后重新上传。";
    return;
  }
  imageUploading.value = true;
  try {
    await store.uploadProductImage(product.value.id, file);
    ElMessage.success("产品主图已更新");
  } catch (error) {
    imageError.value = `产品主图上传失败：${getErrorMessage(error)}。请重试。`;
  } finally {
    imageUploading.value = false;
  }
}

function clearError() {
  imageError.value = "";
  store.clearError();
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
      v-if="imageError || store.error"
      :title="imageError || store.error"
      type="error"
      show-icon
      @close="clearError"
    />

    <template v-if="product">
      <section class="content-panel detail-heading">
        <div>
          <div class="heading-tags">
            <el-tag
              :type="product.is_expired ? 'danger' : product.status === 'active' ? 'success' : 'info'"
              size="small"
            >
              {{ product.is_expired ? "已过期" : product.status === "active" ? "已上架" : APPROVAL_LABELS[product.approval_status ?? "approved"] }}
            </el-tag>
            <el-tag v-for="tag in product.tags" :key="tag.id" size="small">{{ tag.name }}</el-tag>
          </div>
          <h1>{{ product.name }}</h1>
          <p>{{ product.description || "暂无产品说明" }}</p>
        </div>
        <span class="code-text">{{ product.code }}</span>
      </section>

      <section class="content-panel" aria-labelledby="product-image-heading">
        <div class="panel-toolbar">
          <h2 id="product-image-heading" class="product-image-title">产品主图</h2>
          <el-upload
            v-if="canEditImage"
            accept="image/png,image/jpeg,image/webp"
            :auto-upload="false"
            :show-file-list="false"
            :disabled="imageUploading"
            :on-change="uploadImage"
          >
            <el-button type="primary" :loading="imageUploading" :disabled="imageUploading">
              {{ product.image_url ? "替换主图" : "上传主图" }}
            </el-button>
          </el-upload>
        </div>
        <div class="product-image-content">
          <el-image
            v-if="product.image_url"
            class="product-image-preview"
            :src="product.image_url"
            :alt="`${product.name}主图`"
            :preview-src-list="[product.image_url]"
            preview-teleported
            fit="contain"
          >
            <template #error><span class="product-image-placeholder">图片加载失败</span></template>
          </el-image>
          <div v-else class="product-image-preview product-image-placeholder">
            <el-icon><Picture /></el-icon>
            <span>暂无产品图片</span>
          </div>
          <p class="product-image-help">
            用于产品管理和插件选品展示。<template v-if="canEditImage">支持 PNG、JPEG、WebP，单张不超过 10 MB。</template>
          </p>
        </div>
      </section>

      <section class="content-panel">
        <h2>基础信息</h2>
        <el-descriptions :column="2" border>
          <el-descriptions-item label="产品编号">{{ product.code }}</el-descriptions-item>
          <el-descriptions-item label="产品名称">{{ product.name }}</el-descriptions-item>
          <el-descriptions-item label="型号">{{ product.model || "—" }}</el-descriptions-item>
          <el-descriptions-item label="所属类目">{{ categoryPath }}</el-descriptions-item>
          <el-descriptions-item label="所属品牌">{{ brandName }}</el-descriptions-item>
          <el-descriptions-item label="价格">{{ product.price || "—" }}</el-descriptions-item>
          <el-descriptions-item label="有效期">
            <span :class="{ 'expired-text': product.is_expired }">
              {{ product.valid_until || "长期有效" }}{{ product.is_expired ? "（已过期，不可使用）" : "" }}
            </span>
          </el-descriptions-item>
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

.expired-text {
  color: var(--color-danger);
  font-weight: var(--font-weight-title);
}

h2 {
  margin-bottom: 16px;
  color: var(--color-text-heading);
  font-size: var(--font-size-title);
}
.product-image-title {
  margin: 0;
}

.product-image-content {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--spacing-card);
}

.product-image-preview {
  width: 160px;
  height: 160px;
  flex-shrink: 0;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-button);
  background: var(--color-bg-subtle);
}

.product-image-placeholder {
  display: flex;
  width: 100%;
  height: 100%;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: calc(var(--spacing-card) / 2);
  color: var(--color-text-secondary);
}

.product-image-preview.product-image-placeholder {
  width: 160px;
  height: 160px;
}

.product-image-help {
  margin: 0;
  color: var(--color-text-secondary);
  font-size: var(--font-size-body);
}
</style>
