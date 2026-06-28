<script setup lang="ts">
import { computed, onMounted, watch } from "vue";
import { useQuantityStore } from "../../stores/quantity";

const props = defineProps<{ recordId: string }>();
const store = useQuantityStore();

const record = computed(() => store.currentSyncRecord);

function formatDateTime(value?: string | null) {
  return value ? value.replace("T", " ").replace("Z", "").slice(0, 19) : "—";
}

function formatDuration(ms: number): string {
  if (ms < 1000) return `${ms} ms`;
  return `${(ms / 1000).toFixed(1)} s`;
}

function statusLabel(status: string): { type: "success" | "danger"; label: string } {
  return status === "success"
    ? { type: "success", label: "成功" }
    : { type: "danger", label: "失败" };
}

// 原始数据展示推送过来的模型组件结构，复用算量详情页「按组件查看」的树形视觉：
// 每个组件一行汇总（▾ + 组件名 + 面数 / 部品数），其下按 1.1 / 1.2 列出面与部品明细。
interface ModelRow {
  key: string;
  kind: "component" | "face" | "part";
  index: string;
  name: string;
  materialTag?: string;
  typeLabel: string;
  metric: string;
  count?: string;
}

const modelRows = computed<ModelRow[]>(() => {
  const r = record.value;
  if (!r) return [];
  const components = r.payload.model ?? [];
  const rows: ModelRow[] = [];
  components.forEach((comp, ci) => {
    rows.push({
      key: `${comp.id}`,
      kind: "component",
      index: String(ci + 1),
      name: comp.name,
      typeLabel: "组件",
      metric: "—",
      count: `${comp.faces.length} 面 · ${comp.parts.length} 部品`,
    });
    let child = 0;
    for (const face of comp.faces) {
      child++;
      rows.push({
        key: `${comp.id}:${face.id}`,
        kind: "face",
        index: `${ci + 1}.${child}`,
        name: face.code,
        materialTag: face.material_tag,
        typeLabel: "面",
        metric: `${face.area_m2} ㎡`,
      });
    }
    for (const part of comp.parts) {
      child++;
      rows.push({
        key: `${comp.id}:${part.id}`,
        kind: "part",
        index: `${ci + 1}.${child}`,
        name: part.name,
        materialTag: part.material_tag,
        typeLabel: "部品",
        metric: `${part.quantity} ${part.unit}`,
      });
    }
  });
  return rows;
});

const componentCount = computed(() => (record.value?.payload.model ?? []).length);
const faceCount = computed(() =>
  (record.value?.payload.model ?? []).reduce((total, comp) => total + comp.faces.length, 0),
);
const partCount = computed(() =>
  (record.value?.payload.model ?? []).reduce((total, comp) => total + comp.parts.length, 0),
);

const rawJson = computed(() =>
  record.value ? JSON.stringify(record.value.payload, null, 2) : "",
);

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
            <p class="muted">同步记录详情 · SU 插件推送记录 · 模型来源 {{ record.model_source_version }}</p>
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
            <dt>耗时</dt>
            <dd>{{ formatDuration(record.duration_ms) }}</dd>
          </div>
          <div class="summary-item">
            <dt>组件 / 面 / 部品</dt>
            <dd>{{ record.component_count }} / {{ record.face_count }} / {{ record.part_count }}</dd>
          </div>
          <div class="summary-item">
            <dt>关联算量单</dt>
            <dd>{{ record.sheet_id ?? "未落库" }}</dd>
          </div>
          <div v-if="record.status === 'failed'" class="summary-item summary-error">
            <dt>异常原因</dt>
            <dd>{{ record.error_code }}：{{ record.error_message }}</dd>
          </div>
        </dl>
      </section>

      <!-- 原始数据：展示推送过来的模型组件结构，复用算量详情页「按组件查看」样式 -->
      <section class="content-panel quantity-component-panel">
        <div class="panel-heading">
          <div>
            <h3>原始数据</h3>
            <p class="muted">SU 插件本次推送的模型组件，按组件 → 面 / 部品树形展示。</p>
          </div>
          <span class="detail-count">{{ componentCount }} 个组件 · {{ faceCount }} 面 · {{ partCount }} 部品</span>
        </div>

        <div class="quantity-table-wrap">
          <table class="quantity-component-table">
            <thead>
              <tr>
                <th class="index-cell">#</th>
                <th>名称 / 材质</th>
                <th>类型</th>
                <th class="number-cell">算量</th>
              </tr>
            </thead>
            <tbody>
              <tr
                v-for="row in modelRows"
                :key="row.key"
                :class="row.kind === 'component' ? 'component-row' : 'part-row'"
              >
                <td class="index-cell">{{ row.index }}</td>
                <td>
                  <span v-if="row.kind === 'component'" class="tree-toggle">▾</span>
                  <span v-else class="tree-spacer"></span>
                  <strong v-if="row.kind === 'component'" class="component-name">{{ row.name }}</strong>
                  <span v-else class="part-name">{{ row.name }}</span>
                  <span v-if="row.count" class="row-count">{{ row.count }}</span>
                  <span v-if="row.materialTag" class="material-pill">{{ row.materialTag }}</span>
                </td>
                <td>
                  <span
                    class="tag"
                    :class="{
                      neutral: row.kind === 'component',
                      primary: row.kind === 'part',
                    }"
                  >{{ row.typeLabel }}</span>
                </td>
                <td class="number-cell" :class="{ muted: row.metric === '—' }">{{ row.metric }}</td>
              </tr>
              <tr v-if="modelRows.length === 0">
                <td colspan="4" class="empty">暂无模型组件数据</td>
              </tr>
            </tbody>
          </table>
        </div>

        <details class="raw-json">
          <summary>查看原始 JSON</summary>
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

.summary-error dd {
  color: var(--color-danger);
}

/* 模型组件树形表：复用算量详情页「按组件查看」的表格样式，排版走全局 quantity 排版 */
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
  min-width: 720px;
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

.part-row td:first-child,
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

.tree-spacer::before {
  content: "";
}

.part-name {
  color: var(--color-text-heading);
  font-weight: var(--font-weight-title);
}

.row-count {
  display: inline-flex;
  align-items: center;
  margin-left: 8px;
  padding: 2px 7px;
  border-radius: var(--radius-tag);
  font-size: var(--font-size-caption);
  font-weight: var(--font-weight-badge);
  line-height: 1.5;
  color: var(--color-text-secondary);
  background: var(--color-bg-subtle);
}

.component-name {
  color: var(--color-text-heading);
  font-weight: var(--font-weight-heading);
}

.material-pill,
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

.material-pill {
  color: #7c3aed;
  background: #f3e8ff;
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
  color: var(--color-text-secondary);
}

.number-cell {
  width: 140px;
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
