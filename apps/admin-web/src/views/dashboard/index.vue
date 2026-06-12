<template>
  <section class="ops-page">
    <div class="ops-toolbar">
      <div>
        <h1 class="page-title">运营概览</h1>
        <div class="page-subtitle">渲染任务、转化线索和系统健康状态一目了然。</div>
      </div>
      <el-button type="primary" :loading="loading" @click="loadDashboard">刷新数据</el-button>
    </div>

    <div class="metric-grid">
      <div v-for="metric in metrics" :key="metric.label" class="metric-card">
        <div class="metric-label">{{ metric.label }}</div>
        <div class="metric-value">{{ metric.value }}</div>
        <div class="metric-footer">
          <span class="metric-delta" :class="metric.trend">
            <span v-if="metric.trend === 'up'">&#8593;</span>
            <span v-else-if="metric.trend === 'down'">&#8595;</span>
            <span v-else>&#8212;</span>
            {{ metric.change }}
          </span>
        </div>
        <svg v-if="metric.sparkline" class="metric-spark" viewBox="0 0 64 28">
          <polyline
            :points="metric.sparkline"
            fill="none"
            :stroke="metric.sparkColor"
            stroke-width="1.5"
            stroke-linecap="round"
          />
        </svg>
      </div>
    </div>

    <div class="dashboard-charts">
      <div class="content-panel chart-panel chart-main">
        <div class="panel-heading">
          <div class="panel-title">渲染趋势</div>
          <div class="chart-tabs">
            <button
              v-for="d in [7, 30]" :key="d"
              class="chart-tab"
              :class="{ active: trendDays === d }"
              @click="trendDays = d"
            >{{ d }}天</button>
          </div>
        </div>
        <div ref="barChartRef" class="chart-body"></div>
      </div>
      <div class="content-panel chart-panel chart-side">
        <div class="panel-heading">
          <div class="panel-title">任务状态分布</div>
        </div>
        <div ref="pieChartRef" class="chart-body"></div>
      </div>
    </div>

    <div class="dashboard-grid">
      <div class="content-panel">
        <div class="panel-heading">
          <div class="panel-title">最近渲染任务</div>
          <router-link to="/supply/admin/render-jobs" class="panel-link">查看全部</router-link>
        </div>
        <el-table :data="jobs.slice(0, 5)" empty-text="暂无渲染任务" size="small" class="data-table">
          <el-table-column label="ID" width="100">
            <template #default="{ row }">
              <span class="code-text">{{ row.id?.slice(0, 8) }}...</span>
            </template>
          </el-table-column>
          <el-table-column label="状态" width="100">
            <template #default="{ row }">
              <span class="status-tag" :class="getJobStatusClass(row.status)">{{ getJobStatusText(row.status) }}</span>
            </template>
          </el-table-column>
          <el-table-column label="用户" min-width="120">
            <template #default="{ row }">
              <span class="sensitive-text">{{ (row.user_id || '').slice(0, 10) }}...</span>
            </template>
          </el-table-column>
          <el-table-column label="耗时" width="90">
            <template #default="{ row }">{{ formatDuration(row.created_at, row.updated_at) }}</template>
          </el-table-column>
          <el-table-column label="时间" width="120">
            <template #default="{ row }">{{ formatRelative(row.created_at) }}</template>
          </el-table-column>
        </el-table>
      </div>

      <div class="content-panel">
        <div class="panel-heading">
          <div class="panel-title">最近线索</div>
          <router-link to="/supply/admin/leads" class="panel-link">查看全部</router-link>
        </div>
        <el-table :data="leads.slice(0, 5)" empty-text="暂无咨询线索" size="small" class="data-table">
          <el-table-column label="手机" width="120">
            <template #default="{ row }">
              <span class="sensitive-text">{{ maskPhone(row.phone) }}</span>
            </template>
          </el-table-column>
          <el-table-column label="状态" width="100">
            <template #default="{ row }">
              <span class="status-tag" :class="getLeadStatusClass(row.status)">{{ getLeadStatusText(row.status) }}</span>
            </template>
          </el-table-column>
          <el-table-column label="风格" min-width="80">
            <template #default="{ row }">{{ (row.style_template_id || '').slice(0, 10) }}...</template>
          </el-table-column>
          <el-table-column label="时间" width="120">
            <template #default="{ row }">{{ formatRelative(row.created_at) }}</template>
          </el-table-column>
        </el-table>
      </div>
    </div>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch, nextTick } from "vue";
import * as echarts from "echarts/core";
import { BarChart, PieChart } from "echarts/charts";
import { GridComponent, TooltipComponent, LegendComponent } from "echarts/components";
import { CanvasRenderer } from "echarts/renderers";

echarts.use([BarChart, PieChart, GridComponent, TooltipComponent, LegendComponent, CanvasRenderer]);

import {
  getAdminDashboardSummary,
  getErrorMessage,
  type AdminDashboardSummary,
  type ConsultLead,
  type RenderJobListItem,
  type RenderJobStatus,
} from "../../api/client";

const jobs = ref<RenderJobListItem[]>([]);
const leads = ref<ConsultLead[]>([]);
const loading = ref(false);
const summary = ref<AdminDashboardSummary | null>(null);
const trendDays = ref(7);

const barChartRef = ref<HTMLDivElement | null>(null);
const pieChartRef = ref<HTMLDivElement | null>(null);
let barChart: echarts.ECharts | null = null;
let pieChart: echarts.ECharts | null = null;

const metrics = computed(() => {
  const s = summary.value;
  const trend = (s as any)?.daily_trend as { date: string; success_count: number; failed_count: number }[] | undefined;
  return [
    {
      label: "今日渲染",
      value: s?.task_counts ? Object.values(s.task_counts).reduce((a: number, b: number) => a + b, 0) : 0,
      change: "较昨日", trend: "up",
      sparkline: buildSparkline(trend?.map((d) => d.success_count + d.failed_count)),
      sparkColor: "#2563EB",
    },
    {
      label: "渲染成功率",
      value: formatPercent(s),
      change: "近7日", trend: "up",
      sparkline: buildSparkline(trend?.map((d) => {
        const total = d.success_count + d.failed_count;
        return total > 0 ? d.success_count / total : 0;
      })),
      sparkColor: "#10B981",
    },
    {
      label: "新增线索",
      value: s?.lead_counts?.total ?? 0,
      change: "今日", trend: "up",
      sparkline: null,
      sparkColor: "#2563EB",
    },
    {
      label: "活跃用户",
      value: summary.value ? 1 : 0,
      change: "今日", trend: "—",
      sparkline: null,
      sparkColor: "#9CA3AF",
    },
  ];
});

function buildSparkline(values: number[] | undefined): string | null {
  if (!values || values.length < 2) return null;
  const max = Math.max(...values);
  const min = Math.min(...values);
  const range = max - min || 1;
  const stepX = 64 / (values.length - 1);
  return values
    .map((v, i) => `${i * stepX},${28 - ((v - min) / range) * 24 - 2}`)
    .join(" ");
}

function formatPercent(s: AdminDashboardSummary | null): string {
  if (!s?.task_counts) return "—";
  const total = Object.values(s.task_counts).reduce((a: number, b: number) => a + b, 0);
  if (total === 0) return "—";
  const succeeded = s.task_counts.SUCCEEDED ?? 0;
  return Math.round((succeeded / total) * 100) + "%";
}

function getJobStatusText(status: RenderJobStatus): string {
  const map: Record<string, string> = {
    CREATED: "已创建", EXPIRED: "已过期", FAILED: "失败",
    PARTIAL_READY: "部分成功", PLAN_RESOLVED: "户型已解析", QUEUED: "排队中",
    RENDERING: "渲染中", STRUCTURE_READY: "结构就绪", SUCCEEDED: "成功",
  };
  return map[status] ?? status;
}

function getJobStatusClass(status: RenderJobStatus): string {
  if (status === "SUCCEEDED" || status === "PARTIAL_READY") return "success";
  if (status === "FAILED" || status === "EXPIRED") return "failed";
  if (status === "QUEUED") return "pending";
  if (status === "RENDERING") return "processing";
  return "closed";
}

function getLeadStatusText(status: string): string {
  const map: Record<string, string> = {
    new: "新线索", contacted: "待跟进", closed: "已关闭", invalid: "无效",
  };
  return map[status] ?? status;
}

function getLeadStatusClass(status: string): string {
  if (status === "new") return "new";
  if (status === "contacted") return "processing";
  if (status === "invalid") return "failed";
  if (status === "closed") return "closed";
  return "pending";
}

function maskPhone(phone: string): string {
  if (!phone) return "—";
  return phone.length === 11 ? `${phone.slice(0, 3)}****${phone.slice(7)}` : phone;
}

function formatDuration(start: string | null | undefined, end: string | null | undefined): string {
  if (!start || !end) return "—";
  const s = new Date(start).getTime(), e = new Date(end).getTime();
  if (Number.isNaN(s) || Number.isNaN(e)) return "—";
  const sec = Math.floor((e - s) / 1000);
  if (sec < 60) return `${sec}s`;
  if (sec < 3600) return `${Math.floor(sec / 60)}m`;
  return `${Math.floor(sec / 3600)}h`;
}

function formatRelative(iso: string | null | undefined): string {
  if (!iso) return "—";
  const diff = Date.now() - new Date(iso).getTime();
  if (Number.isNaN(diff) || diff < 0) return "—";
  if (diff < 60000) return "刚刚";
  if (diff < 3600000) return `${Math.floor(diff / 60000)} 分钟前`;
  if (diff < 86400000) return `${Math.floor(diff / 3600000)} 小时前`;
  return `${Math.floor(diff / 86400000)} 天前`;
}

function initCharts(): void {
  if (barChartRef.value && !barChart) {
    barChart = echarts.init(barChartRef.value);
    barChart.setOption({
      tooltip: { trigger: "axis" },
      grid: { left: 40, right: 16, top: 16, bottom: 24 },
      xAxis: { type: "category", data: ["暂无数据"], axisLabel: { color: "#9CA3AF", fontSize: 11 } },
      yAxis: { type: "value", axisLabel: { color: "#9CA3AF", fontSize: 11 }, splitLine: { lineStyle: { color: "#F3F4F6" } } },
      series: [
        { name: "成功", type: "bar", data: [0], itemStyle: { color: "#2563EB", borderRadius: [4, 4, 0, 0] }, barWidth: 16 },
        { name: "失败", type: "bar", data: [0], itemStyle: { color: "#F59E0B", borderRadius: [4, 4, 0, 0] }, barWidth: 16 },
      ],
    });
  }
  if (pieChartRef.value && !pieChart) {
    pieChart = echarts.init(pieChartRef.value);
    pieChart.setOption({
      tooltip: { trigger: "item" },
      legend: { bottom: 0, textStyle: { color: "#6B7280", fontSize: 11 } },
      series: [{
        type: "pie", radius: ["55%", "80%"], center: ["50%", "45%"],
        label: { show: false },
        emphasis: { scale: false },
        data: [
          { value: 0, name: "成功", itemStyle: { color: "#10B981" } },
          { value: 0, name: "失败", itemStyle: { color: "#EF4444" } },
          { value: 1, name: "排队中", itemStyle: { color: "#F59E0B" } },
          { value: 0, name: "渲染中", itemStyle: { color: "#2563EB" } },
        ],
      }],
    });
  }
}

function updateCharts(): void {
  const s = summary.value;
  if (barChart) {
    const trend = (s as any)?.daily_trend ?? [];
    barChart.setOption({
      xAxis: { data: trend.length ? trend.map((d: any) => d.date) : ["暂无数据"] },
      series: [
        { data: trend.length ? trend.map((d: any) => d.success_count ?? 0) : [0] },
        { data: trend.length ? trend.map((d: any) => d.failed_count ?? 0) : [0] },
      ],
    });
  }
  if (pieChart && s?.task_counts) {
    pieChart.setOption({
      series: [{
        data: [
          { value: s.task_counts.SUCCEEDED ?? 0, name: "成功" },
          { value: s.task_counts.FAILED ?? 0, name: "失败" },
          { value: (s.task_counts.QUEUED ?? 0) + (s.task_counts.RENDERING ?? 0), name: "排队中" },
          { value: (s.task_counts.CREATED ?? 0) + (s.task_counts.PLAN_RESOLVED ?? 0) + (s.task_counts.STRUCTURE_READY ?? 0) + (s.task_counts.PARTIAL_READY ?? 0) + (s.task_counts.EXPIRED ?? 0), name: "其他" },
        ].filter(d => d.value > 0),
      }],
    });
  }
}

async function loadDashboard(): Promise<void> {
  loading.value = true;
  try {
    summary.value = await getAdminDashboardSummary();
    jobs.value = summary.value.recent_render_jobs ?? [];
    leads.value = summary.value.recent_leads ?? [];
    await nextTick();
    initCharts();
    updateCharts();
  } catch {
    summary.value = null;
    jobs.value = [];
    leads.value = [];
  } finally {
    loading.value = false;
  }
}

onMounted(() => { void loadDashboard(); });
onUnmounted(() => { barChart?.dispose(); pieChart?.dispose(); });
watch(trendDays, () => updateCharts());
</script>

<style scoped>
.metric-card { position: relative; }

.metric-footer {
  margin-top: 8px;
  display: flex;
  align-items: center;
  gap: 8px;
}
.metric-delta {
  font-size: 12px;
  color: #9CA3AF;
}
.metric-delta.up { color: #10B981; }
.metric-delta.down { color: #EF4444; }

.metric-spark {
  position: absolute;
  right: 16px;
  bottom: 16px;
  width: 64px;
  height: 28px;
}

.dashboard-charts {
  display: grid;
  grid-template-columns: 2fr 1fr;
  gap: 16px;
}
.chart-body { width: 100%; height: 280px; }

.chart-tabs {
  display: flex;
  gap: 4px;
  background: #F3F4F6;
  border-radius: 6px;
  padding: 2px;
}
.chart-tab {
  border: none;
  background: none;
  padding: 4px 12px;
  font-size: 12px;
  border-radius: 4px;
  color: #6B7280;
  cursor: pointer;
}
.chart-tab.active { background: #fff; color: #111827; box-shadow: 0 1px 2px rgba(0,0,0,0.06); }

.dashboard-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 16px;
}

.panel-link {
  font-size: 12px;
  color: #2563EB;
}
.panel-link:hover { text-decoration: underline; }
</style>
