<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { useRouter } from "vue-router";
import { useIdentityStore } from "../../stores/identity";
import { quantityRepository } from "../../quantity/quantityRepository";
import { syncRecordRepository } from "../../quantity/syncRecordRepository";
import type { QuantitySheetListItem, QuantitySyncRecord } from "../../quantity/quantity.types";
import { useLocalPagination } from "../../composables/useLocalPagination";

const props = defineProps<{ projectId: string; projectCode: string }>();
const router = useRouter();
const identity = useIdentityStore();
const canRead = computed(() => identity.hasPermission("quantity:read"));
const canReadPrices = computed(() => identity.hasPermission("quantity:price:read"));
const activeTab = ref("sheets");
watch(canRead, (allowed) => {
  if (!allowed) activeTab.value = "products";
  else if (activeTab.value === "products") activeTab.value = "sheets";
}, { immediate: true });
const sheets = ref<QuantitySheetListItem[]>([]);
const records = ref<QuantitySyncRecord[]>([]);
const sheetsLoading = ref(false);
const recordsLoading = ref(false);
const sheetsError = ref("");
const recordsError = ref("");
const error = computed(() => [recordsError.value, sheetsError.value].filter(Boolean).join("；"));
const reloadKey = ref(0);
const { currentPage: sheetPage, pageSize: sheetPageSize, total: sheetTotal, pagedItems: pagedSheets } =
  useLocalPagination(sheets, [() => props.projectCode]);
const { currentPage: recordPage, pageSize: recordPageSize, total: recordTotal, pagedItems: pagedRecords } =
  useLocalPagination(records, [() => props.projectCode]);

watch([() => props.projectCode, canRead, reloadKey], async ([code, allowed], _previous, onCleanup) => {
  let stale = false;
  onCleanup(() => { stale = true; });
  sheets.value = [];
  records.value = [];
  sheetsError.value = "";
  recordsError.value = "";
  sheetsLoading.value = false;
  recordsLoading.value = false;
  if (!allowed || !code) return;
  sheetsLoading.value = true;
  recordsLoading.value = true;
  await Promise.all([
    quantityRepository.listSheets({ keyword: code }).then((response) => {
      if (!stale) sheets.value = response.items.filter((item) => item.project_code === code);
    }).catch(() => {
      if (!stale) sheetsError.value = "加载项目算量单失败";
    }).finally(() => {
      if (!stale) sheetsLoading.value = false;
    }),
    syncRecordRepository.listSyncRecords({ keyword: code }).then((response) => {
      if (!stale) records.value = response.items.filter((item) => item.project_code === code);
    }).catch(() => {
      if (!stale) recordsError.value = "加载项目算量同步记录失败";
    }).finally(() => {
      if (!stale) recordsLoading.value = false;
    }),
  ]);
}, { immediate: true });

function formatTime(value?: string | null) {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "—";
  return new Intl.DateTimeFormat("zh-CN", {
    timeZone: "Asia/Shanghai", year: "numeric", month: "2-digit", day: "2-digit",
    hour: "2-digit", minute: "2-digit", hourCycle: "h23",
  }).format(date).replace(/\//g, "-");
}

function amount(sheet: QuantitySheetListItem) {
  if (sheet.latest_operation_version_no == null) return "未生成版本";
  return Number(sheet.total_amount) > 0 ? sheet.total_amount : "待计价";
}
</script>

<template>
  <section class="content-panel">
    <el-alert v-if="canRead && error" :title="error" type="error" show-icon :closable="false">
      <el-button link type="primary" @click="reloadKey++">重新加载</el-button>
    </el-alert>
    <el-tabs v-model="activeTab">
      <el-tab-pane v-if="canRead" label="算量单信息" name="sheets">
        <section data-section="project-quantity-sheets">
          <el-table :data="pagedSheets" v-loading="sheetsLoading" class="data-table" row-key="id"
            :empty-text="sheetsError ? '算量单加载失败，请重试' : '暂无该项目的算量单'">
            <el-table-column prop="name" label="算量单名称" min-width="180" show-overflow-tooltip />
            <el-table-column label="模型版本" width="120">
              <template #default="{ row }">{{ row.latest_model_version_no == null ? '未生成' : `V${row.latest_model_version_no}` }}</template>
            </el-table-column>
            <el-table-column label="运营版本" width="120">
              <template #default="{ row }">{{ row.latest_operation_version_no == null ? '未生成' : `V${row.latest_operation_version_no}` }}</template>
            </el-table-column>
            <el-table-column label="状态" width="100">
              <template #default="{ row }">
                <el-tag v-if="row.latest_operation_status" :type="row.latest_operation_status === 'published' ? 'success' : 'info'" size="small">
                  {{ row.latest_operation_status === 'published' ? '已发布' : '草稿' }}
                </el-tag>
                <span v-else>未生成</span>
              </template>
            </el-table-column>
            <el-table-column label="物料匹配" min-width="140">
              <template #default="{ row }">已匹配 {{ row.matched_part_count }}/{{ row.part_count }}</template>
            </el-table-column>
            <el-table-column v-if="canReadPrices" label="方案总价" min-width="130">
              <template #default="{ row }">{{ amount(row) }}</template>
            </el-table-column>
            <el-table-column label="最近推送" min-width="160">
              <template #default="{ row }">{{ formatTime(row.last_synced_at) }}</template>
            </el-table-column>
            <el-table-column label="操作" width="100" fixed="right">
              <template #default="{ row }">
                <el-button link type="primary" size="small" data-action="project-sheet-detail"
                  @click="router.push({ path: `/supply/quantities/${encodeURIComponent(row.id)}`, query: { from: 'project', projectId } })">详情</el-button>
              </template>
            </el-table-column>
          </el-table>
          <div v-if="sheetTotal" class="table-footer">
            <el-pagination v-model:current-page="sheetPage" v-model:page-size="sheetPageSize"
              :total="sheetTotal" :page-sizes="[10, 20, 50, 100]" layout="total, sizes, prev, pager, next" size="small" background />
          </div>
        </section>
      </el-tab-pane>
      <el-tab-pane v-if="canRead" label="同步信息" name="sync">
        <section data-section="project-quantity-sync">
          <el-table :data="pagedRecords" v-loading="recordsLoading" class="data-table" row-key="id"
            :empty-text="recordsError ? '同步记录加载失败，请重试' : '暂无该项目的算量同步记录'">
            <el-table-column label="推送时间" min-width="160">
              <template #default="{ row }">{{ formatTime(row.synced_at) }}</template>
            </el-table-column>
            <el-table-column label="设计名称" min-width="180" show-overflow-tooltip>
              <template #default="{ row }">{{ row.payload.design_name || '-' }}</template>
            </el-table-column>
            <el-table-column label="模型版本号" width="120">
              <template #default="{ row }">{{ row.model_version_no || '—' }}</template>
            </el-table-column>
            <el-table-column label="状态" width="90">
              <template #default="{ row }">
                <el-tag :type="row.status === 'success' ? 'success' : 'danger'" size="small">
                  {{ row.status === 'success' ? '成功' : '失败' }}
                </el-tag>
              </template>
            </el-table-column>
            <el-table-column label="更新内容 / 异常信息" min-width="220" show-overflow-tooltip>
              <template #default="{ row }">{{ row.status === 'failed' ? (row.error_message || row.error_code || '未提供异常说明') : (row.update_content || '-') }}</template>
            </el-table-column>
            <el-table-column label="操作" width="100" fixed="right">
              <template #default="{ row }">
                <el-button link type="primary" size="small" data-action="project-sync-detail"
                  @click="router.push({ path: `/supply/quantities/sync-records/${encodeURIComponent(row.id)}`, query: { from: 'project', projectId } })">详情</el-button>
              </template>
            </el-table-column>
          </el-table>
          <div v-if="recordTotal" class="table-footer">
            <el-pagination v-model:current-page="recordPage" v-model:page-size="recordPageSize"
              :total="recordTotal" :page-sizes="[10, 20, 50, 100]" layout="total, sizes, prev, pager, next" size="small" background />
          </div>
        </section>
      </el-tab-pane>
      <el-tab-pane label="项目产品库" name="products">
        <slot name="products" />
      </el-tab-pane>
    </el-tabs>
  </section>
</template>
