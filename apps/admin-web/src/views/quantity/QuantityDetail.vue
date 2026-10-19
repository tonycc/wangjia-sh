<script setup lang="ts">
import { computed, onMounted, watch } from "vue";
import { useRouter } from "vue-router";
import { useIdentityStore } from "../../stores/identity";
import { useQuantityStore } from "../../stores/quantity";
import type { QuantityPart } from "../../quantity/quantity.types";

const props = defineProps<{ sheetId: string; operationVersionId?: string }>();
const store = useQuantityStore();
const identity = useIdentityStore();
const router = useRouter();
const canReadPrices = computed(() => identity.hasPermission("quantity:price:read"));

const operationVersions = computed(() => store.currentSheet?.operation_versions ?? []);
// 当前展示的运营版本：优先取路由传入的 operationVersionId，缺省时回退到第一个版本。
const activeVersionId = computed(() => props.operationVersionId ?? operationVersions.value[0]?.id);

function selectVersion(versionId: string) {
  if (versionId === activeVersionId.value) return;
  // 通过路由 query 切换运营版本，触发 watch 重新加载对应版本明细。
  router.replace({
    query: { ...router.currentRoute.value.query, operationVersionId: versionId },
  });
}

function versionStatusLabel(status: string): string {
  return status === "draft" ? "草稿" : "已发布";
}

interface ComponentQuantityGroup {
  id: string;
  label: string;
  parts: QuantityPart[];
  area: number;
  length: number;
  volume: number;
  count: number;
}

function toNumber(value: unknown): number {
  const parsed = Number(value);
  return Number.isFinite(parsed) ? parsed : 0;
}

function formatMetric(value: number): string {
  return value > 0 ? value.toFixed(2) : "-";
}

function metricKind(part: QuantityPart): "area" | "length" | "volume" | "count" {
  if (part.unit === "㎡" || part.unit === "m²" || part.unit === "m2") return "area";
  if (part.unit === "mm" || part.unit === "m") return "length";
  if (part.unit === "m³" || part.unit === "m3") return "volume";
  return "count";
}

function metricLabel(part: QuantityPart): string {
  const labels = {
    area: "按面积",
    length: "按长度",
    volume: "按体积",
    count: "按个数",
  };
  return labels[metricKind(part)];
}

function metricValue(part: QuantityPart, kind: "area" | "length" | "volume" | "count"): string {
  return metricKind(part) === kind ? formatMetric(toNumber(part.quantity)) : "-";
}

const componentGroups = computed<ComponentQuantityGroup[]>(() => {
  const sheet = store.currentSheet;
  if (!sheet) return [];

  const groups = new Map<string, ComponentQuantityGroup>();
  for (const part of sheet.parts) {
    const group = groups.get(part.component_id) ?? {
      id: part.component_id,
      label: part.component_name || `组件 ${part.component_id}`,
      parts: [],
      area: 0,
      length: 0,
      volume: 0,
      count: 0,
    };
    const quantity = toNumber(part.quantity);
    const kind = metricKind(part);
    group[kind] += quantity;
    group.parts.push(part);
    groups.set(part.component_id, group);
  }
  return Array.from(groups.values());
});

const totalRows = computed(() => componentGroups.value.reduce((total, group) => total + group.parts.length, 0));

async function load() {
  await store.loadDetail(props.sheetId, canReadPrices.value, props.operationVersionId);
}

onMounted(() => void load());
watch(() => [props.sheetId, props.operationVersionId], () => void load());
</script>

<template>
  <div class="quantity-detail-page">
    <section v-if="store.currentSheet" class="content-panel">
      <div class="sheet-heading">
        <div>
          <p class="eyebrow">{{ store.currentSheet.project_code }}</p>
          <h2>{{ store.currentSheet.name }}</h2>
          <p class="muted">同步状态：{{ store.currentSheet.status }}</p>
        </div>
        <div class="heading-actions">
          <div v-if="canReadPrices" class="total">方案总价 <strong>{{ store.currentSheet.total_amount || "--" }}</strong></div>
        </div>
      </div>
      <div class="version-row">
        <span>模型版本：</span>
        <span v-for="version in store.currentSheet.model_versions" :key="version.id" class="version-tag">模型 V{{ version.version_no }}</span>
        <span class="version-divider">|</span>
        <span>运营版本：</span>
        <div class="version-tabs" role="tablist" :data-action="`version-tablist`">
          <button
            v-for="version in operationVersions"
            :key="version.id"
            type="button"
            role="tab"
            class="version-tab"
            :class="{ active: version.id === activeVersionId }"
            :data-action="`version-tab:${version.id}`"
            :aria-selected="version.id === activeVersionId ? 'true' : 'false'"
            @click="selectVersion(version.id)"
          >
            <span class="version-tab-label">运营 V{{ version.version_no }}</span>
            <span class="version-tab-status" :data-status="version.status">{{ versionStatusLabel(version.status) }}</span>
          </button>
        </div>
      </div>
    </section>
    <p v-else-if="store.detailLoading" class="muted">正在加载算量详情…</p>
    <p v-else-if="store.error" class="error">{{ store.error }}</p>

    <section v-if="store.currentSheet" class="content-panel quantity-component-panel">
      <div class="panel-heading">
        <div>
          <h3>按组件查看</h3>
          <p class="muted">按模型组件汇总部品、材质标签和算量结果。</p>
        </div>
        <span class="detail-count">{{ componentGroups.length }} 个组件 · {{ totalRows }} 条明细</span>
      </div>

      <div class="quantity-table-wrap">
        <table class="quantity-component-table">
          <thead>
            <tr>
              <th class="index-cell">#</th>
              <th>名称 / 材质</th>
              <th>产品信息</th>
              <th>算量标签</th>
              <th class="number-cell">面积 (㎡)</th>
              <th class="number-cell">长度 (mm)</th>
              <th class="number-cell">体积 (m³)</th>
              <th class="number-cell">件数</th>
            </tr>
          </thead>
          <tbody>
            <template v-for="(group, groupIndex) in componentGroups" :key="group.id">
              <tr class="component-row">
                <td class="index-cell">{{ groupIndex + 1 }}</td>
                <td>
                  <span class="tree-toggle">▾</span>
                  <strong>{{ group.label }}</strong>
                  <span class="row-count">{{ group.parts.length }} 条</span>
                </td>
                <td class="muted">模型组件</td>
                <td><span class="tag neutral">汇总</span></td>
                <td class="number-cell">{{ formatMetric(group.area) }}</td>
                <td class="number-cell">{{ formatMetric(group.length) }}</td>
                <td class="number-cell">{{ formatMetric(group.volume) }}</td>
                <td class="number-cell">{{ formatMetric(group.count) }}</td>
              </tr>
              <tr v-for="(part, partIndex) in group.parts" :key="part.id" class="part-row">
                <td class="index-cell">{{ groupIndex + 1 }}.{{ partIndex + 1 }}</td>
                <td>
                  <span class="tree-spacer"></span>
                  <span class="part-name">{{ part.name }}</span>
                  <span class="material-pill">{{ part.material_tag }}</span>
                </td>
                <td>
                  <span v-if="part.mapped_sku_name" class="sku-name">{{ part.mapped_sku_name }}</span>
                  <span v-else class="muted">未匹配产品</span>
                  <small v-if="canReadPrices && part.price_list_name">{{ part.price_list_name }}</small>
                </td>
                <td>
                  <span class="tag primary">{{ metricLabel(part) }}</span>
                  <span class="tag">{{ part.unit }}</span>
                </td>
                <td class="number-cell">{{ metricValue(part, "area") }}</td>
                <td class="number-cell">{{ metricValue(part, "length") }}</td>
                <td class="number-cell">{{ metricValue(part, "volume") }}</td>
                <td class="number-cell">{{ metricValue(part, "count") }}</td>
              </tr>
            </template>
            <tr v-if="componentGroups.length === 0">
              <td colspan="8" class="empty">暂无组件算量明细</td>
            </tr>
          </tbody>
        </table>
      </div>
    </section>
  </div>
</template>

<style scoped>
.quantity-detail-page { display: grid; gap: 10px; }
.sheet-heading, .version-row { display: flex; justify-content: space-between; align-items: center; gap: 14px; }
.heading-actions { display: flex; flex-direction: column; align-items: flex-end; gap: 10px; }
h2, p { margin: 0; }
.eyebrow, .muted { color: var(--color-text-muted); }
.total { color: var(--color-text-secondary); text-align: right; }
.total strong { display: block; color: var(--color-text-primary); font-size: 22px; }
.version-row { justify-content: flex-start; align-items: center; flex-wrap: wrap; gap: 8px; margin-top: 18px; }
.version-tag { padding: 4px 8px; border-radius: 4px; color: var(--color-primary); background: var(--color-primary-light); }
.version-divider { color: var(--color-border); }
.version-tabs { display: inline-flex; flex-wrap: wrap; gap: 4px; }
.version-tab {
  display: inline-flex; align-items: center; gap: 6px;
  padding: 6px 12px; border: 1px solid var(--color-border); border-radius: var(--radius-tag);
  background: var(--color-bg-base); color: var(--color-text-secondary);
  font-size: var(--font-size-body); line-height: 1.4; cursor: pointer; transition: all 0.15s ease;
}
.version-tab:hover { border-color: var(--color-primary); color: var(--color-primary); }
.version-tab.active { border-color: var(--color-primary); color: var(--color-primary); background: var(--color-primary-light); font-weight: var(--font-weight-title); }
.version-tab-status { padding: 1px 6px; border-radius: var(--radius-tag); font-size: var(--font-size-caption); background: var(--color-bg-subtle); color: var(--color-text-muted); }
.version-tab.active .version-tab-status { background: var(--color-primary); color: #fff; }
.quantity-component-panel { padding: 0; overflow: hidden; }
.quantity-component-panel .panel-heading { margin: 0; padding: 14px 16px; border-bottom: 1px solid var(--color-border); }
h3 { margin: 0 0 4px; color: var(--color-text-heading); font-size: var(--font-size-title); }
.detail-count { color: var(--color-text-secondary); font-size: var(--font-size-caption); white-space: nowrap; }
.quantity-table-wrap { width: 100%; overflow-x: auto; }
.quantity-component-table { width: 100%; min-width: 980px; border-collapse: collapse; background: var(--color-bg-base); }
.quantity-component-table th, .quantity-component-table td { padding: 11px 12px; border-bottom: 1px solid var(--color-border); text-align: left; vertical-align: middle; }
.quantity-component-table th { color: var(--color-text-secondary); font-size: var(--font-size-caption); font-weight: var(--font-weight-title); background: var(--color-bg-page); }
.quantity-component-table tbody tr:hover { background: var(--color-bg-page); }
.component-row { background: #fbfcfe; }
.component-row strong { color: var(--color-text-heading); font-weight: var(--font-weight-heading); }
.part-row td:first-child, .index-cell { color: var(--color-text-secondary); }
.index-cell { width: 70px; text-align: right; }
.number-cell { width: 118px; text-align: right !important; font-variant-numeric: tabular-nums; }
.tree-toggle, .tree-spacer { display: inline-flex; width: 20px; color: var(--color-primary); }
.tree-spacer::before { content: ""; }
.part-name { color: var(--color-text-heading); font-weight: var(--font-weight-title); }
.row-count, .tag, .material-pill { display: inline-flex; align-items: center; margin-left: 8px; padding: 2px 7px; border-radius: var(--radius-tag); font-size: var(--font-size-caption); font-weight: var(--font-weight-badge); line-height: 1.5; }
.row-count { color: var(--color-text-secondary); background: var(--color-bg-subtle); }
.material-pill { color: #7c3aed; background: #f3e8ff; }
.tag { color: var(--color-text-secondary); background: var(--color-bg-subtle); }
.tag.primary { color: var(--color-primary); background: var(--color-primary-light); }
.tag.neutral { margin-left: 0; color: var(--color-text-secondary); }
.sku-name { display: block; color: var(--color-text-primary); font-weight: var(--font-weight-title); }
small { display: block; margin-top: 2px; color: var(--color-text-muted); }
.empty { padding: 26px 12px !important; color: var(--color-text-muted); text-align: center !important; }
.error { color: #dc2626; }
@media (max-width: 900px) { .sheet-heading, .quantity-component-panel .panel-heading { align-items: flex-start; flex-direction: column; } .heading-actions { align-items: flex-start; } .total { text-align: left; } }
</style>
