<!--
  管理端列表页脚手架模板
  ------------------------------------------------------------------
  新增管理端列表页时，复制本文件到 src/views/<module>/ 下改名使用，
  按本骨架填充即可满足《管理端 Web 全局设计规范》的列表页章节
  (docs/superpowers/specs/2026-06-28-admin-list-page-style-spec.md)。

  规范要点：
  - 根容器直接用 .ops-page，不叠加仅重申 gap 的冗余根 class。
  - 提示（el-alert）只放根容器顶部，不在表格 panel 内嵌套 alert。
  - 筛选区/内容区各自包裹在 .content-panel 内。
  - 内容区默认占满壳层可用宽度，禁止无意义的窄 max-width；主数据列弹性扩展，操作列合理固定。
  - 表格用 <el-table class="data-table"> + v-loading + empty-text，
    禁用原生 <table>，不在表格场景外置 <el-empty>。
  - .status-tabs 系列为全局类（见 styles.css），不要在 scoped 内重复定义。
  - 颜色/字号/圆角/间距一律用 design token，禁止硬编码。
-->
<script setup lang="ts">
import { onMounted, ref } from "vue";
// import { useXxxStore } from "../../stores/xxx";

// const store = useXxxStore();
const loading = ref(false);
const error = ref("");
const keyword = ref("");
const rows = ref<Record<string, unknown>[]>([]);

async function search() {
  loading.value = true;
  error.value = "";
  try {
    // rows.value = await store.loadXxx({ keyword: keyword.value || undefined });
  } catch (err) {
    error.value = err instanceof Error ? err.message : "加载失败";
  } finally {
    loading.value = false;
  }
}

onMounted(search);
</script>

<template>
  <div class="ops-page">
    <!-- 1. 顶部提示：只在根容器顶部放一处 -->
    <el-alert
      v-if="error"
      :title="error"
      type="error"
      show-icon
      @close="error = ''"
    />

    <!-- 2. 筛选区：.content-panel 内放 .filter-bar 或 .status-tabs + .filter-bar -->
    <section class="content-panel filter-panel">
      <div class="filter-bar">
        <el-input
          v-model="keyword"
          clearable
          placeholder="搜索……"
          style="width: 240px"
          @keyup.enter="search"
          @clear="search"
        />
        <el-button type="primary" @click="search">查询</el-button>
        <!-- 写操作按钮按权限显隐，靠右 -->
        <!-- <el-button type="primary" class="create-button" @click="openCreate">新建XXX</el-button> -->
      </div>
    </section>

    <!-- 3. 内容区：.content-panel 内放 .data-table -->
    <section class="content-panel">
      <el-table
        :data="rows"
        v-loading="loading"
        class="data-table"
        empty-text="暂无数据"
        style="width: 100%"
      >
        <el-table-column label="编号" width="160">
          <template #default="{ row }">
            <span class="code-text">{{ row.code }}</span>
          </template>
        </el-table-column>
        <el-table-column label="名称" min-width="160">
          <template #default="{ row }">{{ row.name || "—" }}</template>
        </el-table-column>
        <el-table-column label="状态" width="110">
          <template #default="{ row }">
            <!-- 优先用 .status-tag + 状态修饰类；或统一 el-tag size="small" disable-transitions -->
            <span class="status-tag" :class="row.statusClass">{{ row.statusLabel }}</span>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="150" fixed="right">
          <template #default="{ row }">
            <el-button link type="primary" size="small" @click="goDetail(row)">详情</el-button>
            <!-- <el-button v-if="canWrite" link type="primary" size="small" @click="openEdit(row)">编辑</el-button> -->
          </template>
        </el-table-column>
      </el-table>
    </section>

    <!-- 4. 新建/编辑弹窗（按需） -->
    <!--
    <el-dialog v-model="dialogVisible" :title="dialogIsEdit ? '编辑XXX' : '新建XXX'" width="520px">
      <el-alert v-if="formError" :title="formError" type="error" :closable="false" show-icon class="form-error" />
      <el-form label-position="top"> </el-form>
      <template #footer>
        <el-button @click="dialogVisible = false">取消</el-button>
        <el-button type="primary" @click="submit">{{ dialogIsEdit ? "保存" : "创建" }}</el-button>
      </template>
    </el-dialog>
    -->
  </div>
</template>

<style scoped>
/* 仅写页面特有的单元格样式；通用样式优先用 styles.css 全局类。
   不要在此重复 .status-tabs / .status-tab / .tab-count（应上提全局）。 */
</style>
