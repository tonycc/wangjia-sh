<script setup lang="ts">
import { computed, onMounted, watch } from "vue";
import { useQuantityStore } from "../../stores/quantity";
import type { QuantitySyncModelComponent } from "../../quantity/quantity.types";

const props = defineProps<{ recordId: string }>();
const store = useQuantityStore();

const record = computed(() => store.currentSyncRecord);

function formatDateTime(value?: string | null) {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value.replace("T", " ").replace("Z", "").slice(0, 19);
  const parts = new Intl.DateTimeFormat("zh-CN", {
    timeZone: "Asia/Shanghai",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
    hourCycle: "h23",
  }).formatToParts(date);
  const get = (type: Intl.DateTimeFormatPartTypes) => parts.find((part) => part.type === type)?.value ?? "";
  return `${get("year")}-${get("month")}-${get("day")} ${get("hour")}:${get("minute")}:${get("second")}`;
}

function formatDuration(ms: number | null | undefined): string {
  if (ms === null || ms === undefined) return "—";
  if (ms < 1000) return `${ms} ms`;
  return `${(ms / 1000).toFixed(1)} s`;
}

function statusLabel(status: string): { type: "success" | "danger"; label: string } {
  return status === "success"
    ? { type: "success", label: "成功" }
    : { type: "danger", label: "失败" };
}

// 每个组件只展示一行，计量结果按部品单位汇总，和算量详情页保持一致。
type MetricKind = "area" | "length" | "volume" | "count";

interface ComponentSummary {
  key: string;
  index: number;
  name: string;
  area: number;
  length: number;
  volume: number;
  count: number;
  metricLabels: string[];
  projectProductCode?: string | null;
  catalogCode?: string | null;
  productName?: string | null;
  categoryName?: string | null;
  brandName?: string | null;
  tagNames: string[];
}

function mappingFor(component: QuantitySyncModelComponent) {
  return {
    projectProductCode: component.project_product_code ?? null,
    catalogCode: component.catalog_code ?? null,
    productName: component.product_name ?? null,
    categoryName: component.category_name ?? null,
    brandName: component.brand_name ?? null,
    tagNames: component.tag_names ?? [],
  };
}

function toNumber(value: unknown): number {
  const parsed = Number(value);
  return Number.isFinite(parsed) ? parsed : 0;
}

function formatMetric(value: number): string {
  return value > 0 ? value.toFixed(2) : "-";
}

function metricKind(unit: string): MetricKind {
  if (unit === "㎡" || unit === "m²" || unit === "m2") return "area";
  if (unit === "mm" || unit === "m") return "length";
  if (unit === "m³" || unit === "m3") return "volume";
  return "count";
}

function metricLabel(kind: MetricKind): string {
  return {
    area: "按面积",
    length: "按长度",
    volume: "按体积",
    count: "按个数",
  }[kind];
}

const componentRows = computed<ComponentSummary[]>(() => {
  const r = record.value;
  if (!r) return [];
  const components = r.payload.model ?? [];
  return components.map((comp, index) => {
    const mapping = mappingFor(comp);
    const summary: ComponentSummary = {
      key: comp.id,
      index: index + 1,
      name: comp.name,
      area: 0,
      length: 0,
      volume: 0,
      count: 0,
      metricLabels: [],
      ...mapping,
    };
    const metricKinds = new Set<MetricKind>();
    for (const part of comp.parts ?? []) {
      const kind = metricKind(part.unit);
      summary[kind] += toNumber(part.quantity);
      metricKinds.add(kind);
    }
    const quantityTag = comp.quantity_tag?.trim();
    summary.metricLabels = quantityTag
      ? [quantityTag]
      : metricKinds.size
        ? [Array.from(metricKinds, metricLabel).join("+")]
        : [];
    return summary;
  });
});

const componentCount = computed(() => componentRows.value.length);

const rawJson = computed(() =>
  record.value
    ? JSON.stringify(record.value.raw_payload ?? record.value.payload, null, 2)
    : "",
);

function productDisplay(value?: string | null): string {
  return value || "未关联";
}

async function load() {
  await store.loadSyncRecord(props.recordId);
}

onMounted(() => void load());
watch(() => props.recordId, () => void load());
</script>

<template>
  <div class="ops-page quantity-sync-record-detail">
    <p v-if="store.syncRecordLoading" class="muted">正在加载同步记录…</p>
    <p v-else-if="store.error && !record" class="error">{{ store.error }}</p>

    <template v-if="record">
      <!-- 表头：当前记录的汇总信息 -->
      <section class="content-panel summary-panel">
        <div class="summary-heading">
          <div>
            <p class="eyebrow">{{ record.project_code }}</p>
            <h2>{{ record.payload.design_name }}</h2>
            <p class="muted">同步记录详情 · SU 插件推送记录</p>
          </div>
          <div class="summary-status">
            <el-tag :type="statusLabel(record.status).type" disable-transitions>
              {{ statusLabel(record.status).label }}
            </el-tag>
          </div>
        </div>
        <dl class="summary-grid">
          <div class="summary-item">
            <dt>推送时间</dt>
            <dd>{{ formatDateTime(record.synced_at) }}</dd>
          </div>
          <div class="summary-item">
            <dt>处理耗时</dt>
            <dd>{{ formatDuration(record.duration_ms) }}</dd>
          </div>
          <div class="summary-item">
            <dt>组件</dt>
            <dd>{{ componentCount }} 个</dd>
          </div>
          <div class="summary-item">
            <dt>模型版本号</dt>
            <dd>{{ record.model_version_no || "—" }}</dd>
          </div>
          <div class="summary-item summary-update-content">
            <dt>更新内容</dt>
            <dd>{{ record.update_content || "—" }}</dd>
          </div>
          <div v-if="record.status === 'failed'" class="summary-item summary-error">
            <dt>异常信息</dt>
            <dd>
              <span class="error-code">{{ record.error_code || "UNKNOWN_ERROR" }}</span>
              <span>{{ record.error_message || "未提供异常说明" }}</span>
            </dd>
          </div>
          <div v-if="record.status === 'failed'" class="summary-item">
            <dt>是否可重试</dt>
            <dd>{{ record.retriable ? "可以重试" : "不可重试" }}</dd>
          </div>
        </dl>
      </section>

      <!-- 组件数据：按组件汇总计量结果和项目产品映射 -->
      <section class="content-panel quantity-component-panel">
        <div class="panel-heading">
          <div>
            <h3>原始数据</h3>
            <p class="muted">按组件名称展示项目产品和计量结果。</p>
          </div>
          <span class="detail-count">{{ componentCount }} 个组件</span>
        </div>

        <div class="quantity-table-wrap">
          <table class="quantity-component-table">
            <thead>
              <tr>
                <th class="index-cell">#</th>
                <th>组件名称</th>
                <th>产品信息</th>
                <th>算量标签</th>
                <th class="number-cell">面积 (㎡)</th>
                <th class="number-cell">长度 (mm)</th>
                <th class="number-cell">体积 (m³)</th>
                <th class="number-cell">件数</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="row in componentRows" :key="row.key" class="component-row">
                <td class="index-cell">{{ row.index }}</td>
                <td>
                  <span class="tree-toggle">▾</span>
                  <strong class="component-name">{{ row.name }}</strong>
                </td>
                <td>
                  <div v-if="row.productName || row.projectProductCode || row.tagNames.length" class="product-info">
                    <span class="sku-name">{{ productDisplay(row.productName) }}</span>
                    <small v-if="row.projectProductCode">项目产品编码：{{ row.projectProductCode }}</small>
                    <small v-if="row.catalogCode">产品编码：{{ row.catalogCode }}</small>
                    <small v-if="row.categoryName || row.brandName">
                      {{ row.categoryName || "—" }}<span v-if="row.brandName"> · {{ row.brandName }}</span>
                    </small>
                    <small v-if="row.tagNames.length">产品标签：{{ row.tagNames.join("、") }}</small>
                  </div>
                  <span v-else class="muted">未关联产品</span>
                </td>
                <td>
                  <template v-if="row.metricLabels.length">
                    <span v-for="label in row.metricLabels" :key="label" class="tag primary">{{ label }}</span>
                  </template>
                  <span v-else class="muted">—</span>
                </td>
                <td class="number-cell">{{ formatMetric(row.area) }}</td>
                <td class="number-cell">{{ formatMetric(row.length) }}</td>
                <td class="number-cell">{{ formatMetric(row.volume) }}</td>
                <td class="number-cell">{{ formatMetric(row.count) }}</td>
              </tr>
              <tr v-if="componentRows.length === 0">
                <td colspan="8" class="empty">暂无模型组件数据</td>
              </tr>
            </tbody>
          </table>
        </div>

        <details class="raw-json">
          <summary>查看原始推送 JSON</summary>
          <pre>{{ rawJson }}</pre>
        </details>
      </section>
    </template>
  </div>
</template>

<style scoped>
.quantity-sync-record-detail {
  gap: var(--spacing-section);
}

.error {
  color: var(--color-danger);
}

.summary-panel {
  display: flex;
  flex-direction: column;
  gap: 18px;
}

.summary-heading {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: 14px;
}

.summary-heading h2 {
  margin: 0 0 4px;
}

.eyebrow {
  margin: 0 0 4px;
}

.summary-grid {
  margin: 0;
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(200px, 1fr));
  gap: 16px;
}

.summary-item {
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.summary-item dt {
  color: var(--color-text-muted);
  font-size: var(--font-size-caption);
}

.summary-item dd {
  margin: 0;
  color: var(--color-text-primary);
  font-weight: var(--font-weight-title);
  word-break: break-all;
}

.summary-update-content dd {
  white-space: pre-wrap;
}

.summary-error dd {
  color: var(--color-danger);
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.error-code {
  font-size: var(--font-size-caption);
  font-weight: var(--font-weight-title);
}

/* 组件汇总表：复用算量详情页的计量列和汇总样式 */
.quantity-component-panel {
  padding: 0;
  overflow: hidden;
}

.quantity-component-panel .panel-heading {
  margin: 0;
  padding: 14px 16px;
  border-bottom: 1px solid var(--color-border);
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 14px;
}

.quantity-component-panel h3 {
  margin: 0 0 4px;
}

.detail-count {
  color: var(--color-text-secondary);
  font-size: var(--font-size-caption);
  white-space: nowrap;
}

.quantity-table-wrap {
  width: 100%;
  overflow-x: auto;
}

.quantity-component-table {
  width: 100%;
  min-width: 980px;
  border-collapse: collapse;
  background: var(--color-bg-base);
}

.quantity-component-table th,
.quantity-component-table td {
  padding: 11px 12px;
  border-bottom: 1px solid var(--color-border);
  text-align: left;
  vertical-align: middle;
}

.quantity-component-table tbody tr:hover {
  background: var(--color-bg-page);
}

.component-row {
  background: #fbfcfe;
}

.index-cell {
  color: var(--color-text-secondary);
}

.index-cell {
  width: 70px;
  text-align: right;
}

.tree-toggle,
.tree-spacer {
  display: inline-flex;
  width: 20px;
  color: var(--color-primary);
}

.component-name {
  color: var(--color-text-heading);
  font-weight: var(--font-weight-heading);
}

.product-info {
  display: grid;
  gap: 2px;
}

.sku-name {
  color: var(--color-text-primary);
  font-weight: var(--font-weight-title);
}

small {
  color: var(--color-text-muted);
  font-size: var(--font-size-caption);
}

.tag {
  display: inline-flex;
  align-items: center;
  margin-left: 8px;
  padding: 2px 7px;
  border-radius: var(--radius-tag);
  font-size: var(--font-size-caption);
  font-weight: var(--font-weight-badge);
  line-height: 1.5;
}

.tag {
  color: var(--color-text-secondary);
  background: var(--color-bg-subtle);
}

.tag.primary {
  color: var(--color-primary);
  background: var(--color-primary-light);
}

.tag.neutral {
  margin-left: 0;
  color: var(--color-text-secondary);
}

.number-cell {
  width: 118px;
  text-align: right;
  font-variant-numeric: tabular-nums;
}

.number-cell.muted {
  color: var(--color-text-muted);
}

.empty {
  padding: 26px 12px !important;
  color: var(--color-text-muted);
  text-align: center !important;
}

.raw-json {
  margin: 16px;
}

.raw-json summary {
  cursor: pointer;
  color: var(--color-primary);
  font-size: var(--font-size-caption);
}

.raw-json pre {
  margin: 8px 0 0;
  padding: 12px;
  background: var(--color-bg-subtle);
  border-radius: var(--radius-tag);
  font-size: var(--font-size-caption);
  line-height: 1.5;
  overflow-x: auto;
  white-space: pre-wrap;
  word-break: break-all;
}
</style>
