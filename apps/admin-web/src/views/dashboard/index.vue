<template>
  <section v-loading="loading" class="ops-page">
    <template v-if="showOps">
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
          <router-link v-if="canOpenJobs" to="/supply/admin/render-jobs" class="panel-link">查看全部</router-link>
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
          <router-link v-if="canOpenLeads" to="/supply/admin/leads" class="panel-link">查看全部</router-link>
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
    </template>

    <template v-if="showMaterial">
      <el-alert v-if="materialError" class="section-error" :title="materialError" type="error" show-icon :closable="false" />
      <div class="metric-grid">
        <div v-if="showCatalog" class="metric-card">
          <div class="metric-label">品牌</div>
          <div class="metric-value">{{ brands.length }}</div>
          <div class="metric-footer">启用 {{ activeBrandCount }}</div>
        </div>
        <div v-if="showCatalog" class="metric-card">
          <div class="metric-label">产品</div>
          <div class="metric-value">{{ products.length }}</div>
          <div class="metric-footer">启用 {{ activeProductCount }}</div>
        </div>
        <div v-if="showParties" class="metric-card">
          <div class="metric-label">供应商</div>
          <div class="metric-value">{{ parties.length }}</div>
          <div class="metric-footer">启用 {{ activePartyCount }}</div>
        </div>
      </div>

      <div v-if="showCatalog" class="dashboard-grid">
        <div class="content-panel">
          <div class="panel-heading">
            <div class="panel-title">品牌</div>
            <router-link v-if="canOpenCatalog" to="/supply/materials/brands" class="panel-link">品牌管理</router-link>
          </div>
          <el-table :data="brands.slice(0, 5)" empty-text="暂无品牌" size="small" class="data-table">
            <el-table-column label="品牌" min-width="160" prop="name" />
            <el-table-column label="产品数" width="90">
              <template #default="{ row }">{{ productCountByBrand.get(row.id) || 0 }}</template>
            </el-table-column>
            <el-table-column label="状态" width="90">
              <template #default="{ row }">{{ row.status === "active" ? "启用" : "停用" }}</template>
            </el-table-column>
          </el-table>
        </div>
        <div class="content-panel">
          <div class="panel-heading">
            <div class="panel-title">产品</div>
            <router-link v-if="canOpenCatalog" to="/supply/materials/products" class="panel-link">产品管理</router-link>
          </div>
          <el-table :data="products.slice(0, 5)" empty-text="暂无产品" size="small" class="data-table">
            <el-table-column label="产品" min-width="160" prop="name" />
            <el-table-column label="品牌" min-width="120">
              <template #default="{ row }">{{ brandName(row.brand_id) }}</template>
            </el-table-column>
            <el-table-column label="状态" width="90">
              <template #default="{ row }">{{ row.status === "active" ? "启用" : "已停用" }}</template>
            </el-table-column>
          </el-table>
        </div>
      </div>
      <div v-if="showParties" class="content-panel">
        <div class="panel-heading">
          <div class="panel-title">供应商</div>
          <span class="party-links">
            <router-link to="/supply/brand-parties/product" class="panel-link">产品供应商</router-link>
            <router-link to="/supply/brand-parties/design" class="panel-link">设计供应商</router-link>
          </span>
        </div>
        <el-table :data="parties.slice(0, 5)" empty-text="暂无供应商" size="small" class="data-table">
          <el-table-column label="供应商" min-width="160" prop="name" />
          <el-table-column label="登录账号" min-width="180">
            <template #default="{ row }">{{ row.primary_account || "—" }}</template>
          </el-table-column>
          <el-table-column label="状态" width="90">
            <template #default="{ row }">{{ row.status === "active" ? "启用" : "停用" }}</template>
          </el-table-column>
        </el-table>
      </div>
    </template>

    <div v-if="showProjects" class="content-panel">
      <el-alert v-if="projectError" class="section-error" :title="projectError" type="error" show-icon :closable="false" />
      <div class="panel-heading">
        <div class="panel-title">项目</div>
        <router-link to="/supply/projects" class="panel-link">项目列表</router-link>
      </div>
      <div class="metric-line">共 {{ projects.length }} 个项目</div>
      <el-table :data="projects.slice(0, 5)" empty-text="暂无项目" size="small" class="data-table">
        <el-table-column label="项目编号" width="140">
          <template #default="{ row }"><span class="code-text">{{ row.code }}</span></template>
        </el-table-column>
        <el-table-column label="项目名称" min-width="180" prop="name" />
        <el-table-column label="客户" min-width="140" prop="client_name" />
      </el-table>
    </div>

    <div v-if="showQuantity" class="content-panel">
      <el-alert v-if="quantityError" class="section-error" :title="quantityError" type="error" show-icon :closable="false" />
      <div class="panel-heading">
        <div class="panel-title">智能算量</div>
        <router-link to="/supply/quantities" class="panel-link">算量单列表</router-link>
      </div>
      <div class="metric-line">共 {{ quantityTotal }} 张算量单</div>
    </div>

    <div v-if="showOrg" class="content-panel">
      <el-alert v-if="orgError" class="section-error" :title="orgError" type="error" show-icon :closable="false" />
      <div class="panel-heading">
        <div class="panel-title">组织</div>
        <div class="panel-links">
          <router-link v-if="showMembers" to="/supply/users" class="panel-link">用户管理</router-link>
          <router-link v-if="showRoles" to="/supply/roles" class="panel-link">角色管理</router-link>
        </div>
      </div>
      <div class="metric-grid">
        <div v-if="showMembers" class="metric-card">
          <div class="metric-label">用户</div>
          <div class="metric-value">{{ members.length }}</div>
        </div>
        <div v-if="showRoles" class="metric-card">
          <div class="metric-label">角色</div>
          <div class="metric-value">{{ roles.length }}</div>
        </div>
      </div>
    </div>

    <el-empty v-if="!hasOverview" description="当前角色没有可汇总的业务" />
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
  listTenantMembers,
  listTenantRoles,
  type AdminDashboardSummary,
  type ConsultLead,
  type MemberInfo,
  type RenderJobListItem,
  type RenderJobStatus,
  type RoleItem,
} from "../../api/client";
import { listBrandParties, type BrandParty } from "../../api/brandParty";
import { listMaterialBrands, listMaterialProducts, type BrandItem, type ProductItem } from "../../api/material";
import { listProjects, type ProjectResponse } from "../../api/projects";
import { listQuantitySheets } from "../../api/quantity";
import { useIdentityStore } from "../../stores/identity";

const identity = useIdentityStore();
const showOps = computed(() => identity.hasPermission("analytics:dashboard:read"));
const showCatalog = computed(() =>
  identity.hasAnyPermission(
    "material:read",
    "material:write",
    "material:own:write",
    "material:category:manage",
    "material:tag:manage",
    "material:brand:manage",
    "material:product:manage",
  ),
);
const showParties = computed(() => identity.hasPermission("brand_party:manage"));
const showMaterial = computed(() => showCatalog.value || showParties.value);
const showProjects = computed(() => identity.hasPermission("project:read"));
const showQuantity = computed(() => identity.hasAnyPermission("quantity:read", "quantity:sync:read"));
const showMembers = computed(() => identity.hasAnyPermission(
  "tenant:member:manage",
  "tenant:user:manage",
  "tenant:profile:manage",
  "tenant:organization:manage",
  "tenant:session:manage",
));
const showRoles = computed(() => identity.hasAnyPermission("tenant:role:manage", "tenant:permission:read"));
const showOrg = computed(() => showMembers.value || showRoles.value);
const hasOverview = computed(
  () => showOps.value || showMaterial.value || showProjects.value || showQuantity.value || showOrg.value,
);
const canOpenCatalog = computed(() => identity.hasAnyPermission(
  "material:brand:manage",
  "material:product:manage",
  "material:write",
  "material:own:write",
));
const canOpenJobs = computed(() => identity.hasAnyPermission("render:job:read", "admin:read"));
const canOpenLeads = computed(() => identity.hasPermission("admin:leads:write"));

const jobs = ref<RenderJobListItem[]>([]);
const leads = ref<ConsultLead[]>([]);
const brands = ref<BrandItem[]>([]);
const products = ref<ProductItem[]>([]);
const parties = ref<BrandParty[]>([]);
const projects = ref<ProjectResponse[]>([]);
const quantityTotal = ref(0);
const members = ref<MemberInfo[]>([]);
const roles = ref<RoleItem[]>([]);
const loading = ref(false);
const materialError = ref("");
const projectError = ref("");
const quantityError = ref("");
const orgError = ref("");
const summary = ref<AdminDashboardSummary | null>(null);
const trendDays = ref(7);

const activeBrandCount = computed(() => brands.value.filter((item) => item.status === "active").length);
const activeProductCount = computed(() => products.value.filter((item) => item.status === "active").length);
const activePartyCount = computed(() => parties.value.filter((item) => item.status === "active").length);
const productCountByBrand = computed(() => {
  const counts = new Map<string, number>();
  for (const product of products.value) {
    if (!product.brand_id) continue;
    counts.set(product.brand_id, (counts.get(product.brand_id) ?? 0) + 1);
  }
  return counts;
});

function brandName(brandId: string | null): string {
  if (!brandId) return "—";
  return brands.value.find((item) => item.id === brandId)?.name || "—";
}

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

async function loadOps(): Promise<void> {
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
  }
}

async function loadMaterial(): Promise<void> {
  materialError.value = "";
  try {
    const tasks: Promise<void>[] = [];
    if (showCatalog.value) {
      tasks.push(
        listMaterialBrands().then((result) => {
          brands.value = result.brands;
        }),
        listMaterialProducts().then((result) => {
          products.value = result.products;
        }),
      );
    }
    if (showParties.value) {
      tasks.push(
        listBrandParties().then((result) => {
          parties.value = result;
        }),
      );
    }
    await Promise.all(tasks);
  } catch (error) {
    materialError.value = getErrorMessage(error);
  }
}

async function loadProjectSection(): Promise<void> {
  projectError.value = "";
  try {
    projects.value = await listProjects();
  } catch (error) {
    projects.value = [];
    projectError.value = getErrorMessage(error);
  }
}

async function loadQuantitySection(): Promise<void> {
  quantityError.value = "";
  try {
    const result = await listQuantitySheets();
    quantityTotal.value = result.total;
  } catch (error) {
    quantityTotal.value = 0;
    quantityError.value = getErrorMessage(error);
  }
}

async function loadOrg(): Promise<void> {
  orgError.value = "";
  const tenantId = identity.tenantId;
  if (!tenantId) return;
  try {
    const tasks: Promise<void>[] = [];
    if (showMembers.value) {
      tasks.push(
        listTenantMembers(tenantId).then((result) => {
          members.value = result.members;
        }),
      );
    }
    if (showRoles.value) {
      tasks.push(
        listTenantRoles(tenantId).then((result) => {
          roles.value = result.roles;
        }),
      );
    }
    await Promise.all(tasks);
  } catch (error) {
    orgError.value = getErrorMessage(error);
  }
}

async function loadDashboard(): Promise<void> {
  loading.value = true;
  const tasks: Promise<void>[] = [];
  if (showOps.value) tasks.push(loadOps());
  if (showMaterial.value) tasks.push(loadMaterial());
  if (showProjects.value) tasks.push(loadProjectSection());
  if (showQuantity.value) tasks.push(loadQuantitySection());
  if (showOrg.value) tasks.push(loadOrg());
  await Promise.all(tasks);
  loading.value = false;
}

onMounted(() => { void loadDashboard(); });
onUnmounted(() => { barChart?.dispose(); pieChart?.dispose(); });
watch(trendDays, () => updateCharts());
</script>

<style scoped>
.metric-card { position: relative; }

.party-links {
  display: flex;
  gap: 12px;
}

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

.panel-links {
  display: flex;
  gap: 12px;
}

.metric-line {
  padding: 0 16px 12px;
  color: #6b7280;
  font-size: 13px;
}

.section-error {
  margin-bottom: 12px;
}
</style>
