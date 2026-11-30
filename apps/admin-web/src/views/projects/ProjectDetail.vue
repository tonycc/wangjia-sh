<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { useRoute } from "vue-router";
import { useProjectStore } from "../../stores/project";
import { useProjectProductStore } from "../../stores/projectProduct";
import { useLocalPagination } from "../../composables/useLocalPagination";
import ProjectQuantityInfo from "./ProjectQuantityInfo.vue";

const props = defineProps<{ projectId: string }>();
const route = useRoute();
const companyId = computed(() => typeof route.query.company === "string" ? route.query.company : "");
const store = useProjectStore();
const productStore = useProjectProductStore();
const productKeyword = ref("");
const pageError = computed(() => store.error || productStore.error);
const {
  currentPage,
  pageSize,
  total,
  pagedItems: pagedProducts,
} = useLocalPagination(computed(() => productStore.products), [productKeyword]);

watch(() => props.projectId, (id) => {
  productKeyword.value = "";
  return Promise.all([
    store.loadProject(id),
    productStore.loadProducts(id),
  ]);
}, { immediate: true });

function searchProducts() {
  void productStore.loadProducts(props.projectId, productKeyword.value.trim());
}

function resetProductSearch() {
  productKeyword.value = "";
  void productStore.loadProducts(props.projectId, "");
}
</script>

<template>
  <div class="project-detail-page" v-loading="store.detailLoading">
    <el-alert
      v-if="pageError"
      :title="pageError"
      type="error"
      show-icon
      @close="store.error = ''; productStore.clearError()"
    />

    <template v-else-if="store.currentProject?.id === projectId">
      <div class="content-panel">
        <div class="panel-heading">
          <h3 class="panel-title">项目基础信息</h3>
        </div>
        <el-descriptions :column="2" border>
          <el-descriptions-item label="项目编号">
            <span class="code-text">{{ store.currentProject.code }}</span>
          </el-descriptions-item>
          <el-descriptions-item label="项目名称">{{ store.currentProject.name }}</el-descriptions-item>
          <el-descriptions-item label="所属公司">{{ store.currentProject.organizationName || "未分配" }}</el-descriptions-item>
          <el-descriptions-item label="设计供应商">{{ store.currentProject.designSupplierName || "-" }}</el-descriptions-item>
          <el-descriptions-item label="项目地址" :span="2">{{ store.currentProject.address || "-" }}</el-descriptions-item>
          <el-descriptions-item label="创建时间">{{ store.currentProject.createdAt }}</el-descriptions-item>
          <el-descriptions-item label="更新时间">{{ store.currentProject.updatedAt }}</el-descriptions-item>
        </el-descriptions>
      </div>

      <ProjectQuantityInfo :project-id="projectId" :project-code="store.currentProject.code" :company-id="companyId">
        <template #products>
          <div>
            <div class="panel-heading product-heading">
              <div class="product-filter">
                <el-input
                  v-model="productKeyword"
                  clearable
                  placeholder="搜索产品编号、名称、类目、品牌或规格"
                  style="width: 300px"
                  @keyup.enter="searchProducts"
                  @clear="searchProducts"
                />
                <el-button type="primary" @click="searchProducts">查询</el-button>
                <el-button @click="resetProductSearch">重置</el-button>
              </div>
              <span class="product-count">平台产品库共 {{ productStore.products.length }} 个产品</span>
            </div>
            <el-table
              :data="pagedProducts"
              v-loading="productStore.productsLoading"
              class="data-table"
              empty-text="暂无平台产品"
              row-key="id"
              style="width: 100%"
            >
              <el-table-column label="产品图片" width="76" align="center">
                <template #default="{ row }">
                  <el-image
                    v-if="row.primaryImageUrl"
                    :src="row.primaryImageUrl"
                    :preview-src-list="[row.primaryImageUrl]"
                    preview-teleported
                    fit="cover"
                    class="product-thumb"
                  />
                  <span v-else class="muted">—</span>
                </template>
              </el-table-column>
              <el-table-column prop="catalogCode" label="产品编号" min-width="140">
                <template #default="{ row }"><span class="code-text">{{ row.catalogCode }}</span></template>
              </el-table-column>
              <el-table-column prop="productName" label="产品名称" min-width="180" show-overflow-tooltip />
              <el-table-column prop="categoryName" label="类目" min-width="110" show-overflow-tooltip />
              <el-table-column prop="brandName" label="品牌" min-width="110" show-overflow-tooltip />
              <el-table-column label="规格" min-width="120" show-overflow-tooltip>
                <template #default="{ row }">{{ row.spec || "—" }}</template>
              </el-table-column>
              <el-table-column label="标签" min-width="160">
                <template #default="{ row }">
                  <div class="tag-cell">
                    <el-tag v-for="tag in row.tagNames" :key="tag" size="small">{{ tag }}</el-tag>
                    <span v-if="!row.tagNames.length">—</span>
                  </div>
                </template>
              </el-table-column>
            </el-table>
            <div v-if="total > 0" class="table-footer">
              <span class="footer-total">共 {{ total }} 个产品</span>
              <el-pagination
                v-model:current-page="currentPage"
                v-model:page-size="pageSize"
                :page-sizes="[10, 20, 50, 100]"
                :total="total"
                background
                layout="total, sizes, prev, pager, next"
                size="small"
              />
            </div>
          </div>
        </template>
      </ProjectQuantityInfo>
    </template>
  </div>
</template>

<style scoped>
.product-heading { margin-bottom: var(--spacing-card); flex-wrap: wrap; }
.product-filter { display: flex; align-items: center; flex-wrap: wrap; gap: 8px; }
.project-detail-page { display: flex; flex-direction: column; gap: 18px; }
.panel-heading { display: flex; align-items: center; justify-content: space-between; gap: 16px; }
.panel-title { margin: 0 0 16px; font-size: 16px; color: var(--color-text-heading); }
.product-count { color: var(--color-text-secondary); font-size: 13px; }
.product-thumb { width: 40px; height: 40px; border-radius: 6px; border: 1px solid var(--color-border); display: block; margin: 0 auto; }
.muted { color: var(--color-text-muted); }
.tag-cell { display: flex; flex-wrap: wrap; gap: 4px; }
</style>
