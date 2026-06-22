<script setup lang="ts">
import { onMounted, ref } from "vue";
import { useRouter } from "vue-router";
import { useQuantityStore } from "../../stores/quantity";

const store = useQuantityStore();
const router = useRouter();
const keyword = ref("");
const status = ref("");

function search() {
  void store.loadSheets({ keyword: keyword.value || undefined, status: status.value || undefined });
}

onMounted(search);
</script>

<template>
  <div class="quantity-list-page">
    <section class="content-panel filter-panel">
      <div><h2>算量单列表</h2><p>查看 SU 同步的项目模型、运营版本与材料匹配进度。</p></div>
      <div class="filters"><input v-model="keyword" placeholder="项目名称或编号" @keyup.enter="search"><select v-model="status"><option value="">全部状态</option><option value="active">进行中</option></select><button class="primary-action" @click="search">查询</button></div>
    </section>
    <section class="content-panel"><p v-if="store.error" class="error">{{ store.error }}</p><p v-if="store.listLoading" class="muted">正在加载算量单…</p>
      <table v-else class="sheet-table"><thead><tr><th>项目</th><th>当前模型版本</th><th>当前运营版本</th><th>同步状态</th><th>关联方案</th><th></th></tr></thead><tbody>
        <tr v-for="sheet in store.sheets" :key="sheet.id"><td><strong>{{ sheet.name }}</strong><small>{{ sheet.project_code }}</small></td><td>模型 V{{ sheet.latest_model_version_no || "--" }}</td><td>运营 V{{ sheet.latest_operation_version_no || "--" }}</td><td><span class="status">{{ sheet.status }}</span></td><td>--</td><td><button class="link-button" @click="router.push(`/supply/quantities/${sheet.id}`)">查看详情</button></td></tr>
        <tr v-if="store.sheets.length === 0"><td colspan="6" class="empty">暂无算量单</td></tr>
      </tbody></table>
    </section>
  </div>
</template>

<style scoped>
.quantity-list-page { display: grid; gap: 18px; } h2, p { margin: 0; } .filter-panel { display: flex; align-items: end; justify-content: space-between; gap: 16px; } .filter-panel p, small, .muted { color: var(--color-text-muted); } .filters { display: flex; gap: 8px; } input, select { padding: 8px 10px; border: 1px solid var(--color-border); border-radius: 6px; } .sheet-table { width: 100%; border-collapse: collapse; } th, td { padding: 13px; border-bottom: 1px solid var(--color-border); text-align: left; } th { color: var(--color-text-secondary); background: #f8fafc; } small { display: block; margin-top: 3px; } .status { color: var(--color-primary); } .link-button { padding: 0; border: 0; background: none; color: var(--color-primary); cursor: pointer; } .empty { padding: 28px; text-align: center; color: var(--color-text-muted); } .error { color: #dc2626; }
</style>
