<script setup lang="ts">
import { computed, watch } from "vue";
import { useRoute, useRouter } from "vue-router";
import { useProjectStore } from "../../stores/project";
import { useProjectProductStore } from "../../stores/projectProduct";
import { useLocalPagination } from "../../composables/useLocalPagination";
import ProjectQuantityInfo from "./ProjectQuantityInfo.vue";

const props = defineProps<{ projectId: string }>();
const route = useRoute();
const router = useRouter();
const companyId = computed(() => typeof route.query.company === "string" ? route.query.company : "");
const store = useProjectStore();
const productStore = useProjectProductStore();
const pageError = computed(() => store.error || productStore.error);
const {
  currentPage,
  pageSize,
  total,
  pagedItems: pagedProducts,
} = useLocalPagination(computed(() => productStore.products));

watch(() => props.projectId, (id) => Promise.all([
  store.loadProject(id),
  productStore.loadProducts(id),
]), { immediate: true });

function goProductLibrary() {
  router.push({
    path: `/supply/projects/${encodeURIComponent(props.projectId)}/products`,
    query: companyId.value ? { company: companyId.value } : {},
  });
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
          <el-descriptions-item label="客户名称">{{ store.currentProject.clientName || "-" }}</el-descriptions-item>
          <el-descriptions-item label="设计供应商">{{ store.currentProject.designSupplierName || "-" }}</el-descriptions-item>
          <el-descriptions-item label="负责设计师">{{ store.currentProject.designerName || "-" }}</el-descriptions-item>
          <el-descriptions-item label="联系电话">{{ store.currentProject.phone || "-" }}</el-descriptions-item>
          <el-descriptions-item label="项目地址">{{ store.currentProject.address || "-" }}</el-descriptions-item>
          <el-descriptions-item label="创建时间">{{ store.currentProject.createdAt }}</el-descriptions-item>
          <el-descriptions-item label="更新时间">{{ store.currentProject.updatedAt }}</el-descriptions-item>
          <el-descriptions-item label="备注" :span="2">{{ store.currentProject.remark || "-" }}</el-descriptions-item>
        </el-descriptions>
      </div>

      <ProjectQuantityInfo :project-id="projectId" :project-code="store.currentProject.code" :company-id="companyId">
        <template #products>
          <div>
            <div class="panel-heading product-heading">
              <el-button type="primary" @click="goProductLibrary">管理项目产品库</el-button>
              <span class="product-count">共 {{ productStore.products.length }} 个产品</span>
            </div>
            <el-table
              :data="pagedProducts"
              v-loading="productStore.productsLoading"
              class="data-table"
              empty-text="暂无项目产品"
              row-key="id"
              style="width: 100%"
            >
              <el-table-column prop="projectProductCode" label="项目产品编码" min-width="180">
                <template #default="{ row }">
                  <span class="code-text">{{ row.projectProductCode || "未设置" }}</span>
                </template>
              </el-table-column>
              <el-table-column prop="catalogCode" label="产品编号" width="180">
                <template #default="{ row }"><span class="code-text">{{ row.catalogCode }}</span></template>
              </el-table-column>
              <el-table-column prop="productName" label="产品名称" min-width="220" />
              <el-table-column prop="categoryName" label="类目" width="140" />
              <el-table-column prop="brandName" label="品牌" width="130" />
              <el-table-column label="标签" min-width="190">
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
.product-heading { margin-bottom: var(--spacing-card); }
.project-detail-page { display: flex; flex-direction: column; gap: 18px; }
.panel-heading { display: flex; align-items: center; justify-content: space-between; gap: 16px; }
.panel-title { margin: 0 0 16px; font-size: 16px; color: var(--color-text-heading); }
.product-count { color: var(--color-text-secondary); font-size: 13px; }
.tag-cell { display: flex; flex-wrap: wrap; gap: 4px; }
</style>
