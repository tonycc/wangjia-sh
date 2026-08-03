<template>
  <section class="ops-page" v-loading="loading">
    <el-alert v-if="errorMessage" :title="errorMessage" type="error" show-icon :closable="false" />
    <template v-if="asset">
      <section class="content-panel page-heading">
        <div>
          <p class="eyebrow">{{ asset.code }} · {{ asset.semantic_category }}</p>
          <h2>{{ asset.name }}</h2>
          <p class="muted">工作版本 {{ asset.working_content_version || "—" }} · {{ statusLabel(asset.status) }}</p>
        </div>
        <div class="heading-actions">
          <el-button @click="router.push('/admin/design-assets')">返回列表</el-button>
          <span v-if="asset.status === 'draft'" class="muted">质量审核通过后自动发布</span>
        </div>
      </section>

      <section class="content-panel">
        <div class="section-heading"><h3>基础信息</h3><span class="muted">生产对象存储：MinIO</span></div>
        <div class="info-grid">
          <div><span class="label">生命周期</span><strong>{{ statusLabel(asset.status) }}</strong></div>
          <div><span class="label">质量审核</span><strong>{{ qualityLabel(asset.quality_status) }}</strong></div>
          <div><span class="label">发布状态</span><strong :class="{ pass: asset.status === 'active' }">{{ asset.status === "active" ? "已自动发布" : (asset.activation_issue?.message || "待质量审核") }}</strong></div>
        </div>
      </section>

      <section v-if="asset.version" class="content-panel">
        <div class="section-heading"><div><h3>交付文件</h3><p class="muted">同一内容版本下分别维护 2D 彩平、预览 3D 和渲染 3D。</p></div></div>
        <div class="lod-grid">
          <div v-for="purpose in purposes" :key="purpose" class="lod-card">
            <div class="lod-card-title"><strong>{{ purposeLabel(purpose) }}</strong><span :class="['status-tag', lodFor(purpose)?.quality_status === 'passed' ? 'status-active' : 'status-draft']">{{ qualityLabel(lodFor(purpose)?.quality_status || 'pending') }}</span></div>
            <el-image v-if="purpose === 'plan_2d' && lodFor(purpose)?.preview_url" class="lod-preview" :src="lodFor(purpose)?.preview_url || ''" fit="contain" preview-teleported />
            <div v-else class="lod-placeholder">{{ lodFor(purpose) ? `${lodFor(purpose)?.format.toUpperCase()} · ${formatSize(lodFor(purpose)?.byte_size)}` : "尚未上传" }}</div>
            <div class="lod-path">{{ lodFor(purpose)?.object_path || "—" }}</div>
            <input class="file-input" type="file" :accept="purpose === 'plan_2d' ? 'image/png,image/webp' : '.glb,model/gltf-binary'" @change="(event) => upload(purpose, event)" />
          </div>
        </div>
      </section>

      <section v-if="asset.version" class="content-panel">
        <div class="section-heading"><h3>质量审核</h3><span class="muted">审核通过后自动发布当前版本</span></div>
        <div class="review-row">
          <div><strong>质量</strong><span>{{ qualityLabel(asset.version.quality_status) }}</span></div>
          <template v-if="asset.status === 'draft'">
            <el-button size="small" type="success" @click="review('passed')">通过质量</el-button>
            <el-button size="small" type="danger" plain @click="review('failed')">质量不通过</el-button>
          </template>
          <span v-else class="muted">当前版本已自动发布</span>
        </div>
      </section>
    </template>
  </section>
</template>

<script setup lang="ts">
import { onMounted, ref } from "vue";
import { useRoute, useRouter } from "vue-router";
import { getDesignAsset, getErrorMessage, reviewDesignAsset, uploadDesignAssetLod, type DesignAsset, type DesignAssetLod } from "../../api/client";

const route = useRoute();
const router = useRouter();
const asset = ref<DesignAsset | null>(null);
const loading = ref(false);
const errorMessage = ref("");
const purposes: DesignAssetLod["purpose"][] = ["plan_2d", "preview", "render"];
function purposeLabel(purpose: string) { return purpose === "plan_2d" ? "2D 彩平图" : purpose === "preview" ? "预览 3D" : "渲染 3D"; }
function statusLabel(status: string) { return ({ draft: "草稿", active: "已发布", retired: "已退役", blocked: "已阻断" } as Record<string, string>)[status] || status; }
function qualityLabel(status: string) { return ({ pending: "待审核", passed: "已通过", failed: "未通过" } as Record<string, string>)[status] || status; }
function formatSize(size?: number | null) { if (!size) return "—"; return size > 1024 * 1024 ? `${(size / 1024 / 1024).toFixed(1)} MiB` : `${Math.round(size / 1024)} KiB`; }
function lodFor(purpose: string) { return asset.value?.version?.lods.find((lod) => lod.purpose === purpose); }
async function load() {
  loading.value = true;
  try { asset.value = await getDesignAsset(String(route.params.id)); errorMessage.value = ""; } catch (error) { errorMessage.value = getErrorMessage(error, "资产加载失败"); } finally { loading.value = false; }
}
async function upload(purpose: DesignAssetLod["purpose"], event: Event) {
  const file = (event.target as HTMLInputElement).files?.[0];
  if (!file || !asset.value?.version) return;
  loading.value = true;
  try { asset.value = await uploadDesignAssetLod(asset.value.id, asset.value.version.id, purpose, file); } catch (error) { errorMessage.value = getErrorMessage(error, "上传失败"); } finally { loading.value = false; }
}
async function review(decision: "passed" | "failed") {
  if (!asset.value?.version) return;
  loading.value = true;
  try { asset.value = await reviewDesignAsset(asset.value.id, asset.value.version.id, { decision }); } catch (error) { errorMessage.value = getErrorMessage(error, "审核提交失败"); } finally { loading.value = false; }
}
onMounted(load);
</script>

<style scoped>
.page-heading { display: flex; justify-content: space-between; align-items: flex-start; }
.heading-actions { display: flex; gap: 8px; }
.section-heading { display: flex; justify-content: space-between; align-items: baseline; margin-bottom: 16px; }
.section-heading h3 { margin: 0; }
.info-grid { display: grid; grid-template-columns: repeat(3, 1fr); gap: 18px; }
.info-grid > div { display: flex; flex-direction: column; gap: 6px; }
.label { color: #6b7280; font-size: 12px; }
.pass { color: #15803d; }
.lod-grid { display: grid; grid-template-columns: repeat(3, 1fr); gap: 14px; }
.lod-card { min-height: 220px; padding: 14px; border: 1px solid #e5e7eb; border-radius: 8px; }
.lod-card-title, .review-row { display: flex; align-items: center; gap: 10px; }
.lod-card-title { justify-content: space-between; margin-bottom: 10px; }
.lod-preview, .lod-placeholder { width: 100%; height: 130px; background: repeating-conic-gradient(#f3f4f6 0 25%, #fff 0 50%) 50% / 16px 16px; }
.lod-placeholder { display: grid; place-items: center; color: #6b7280; font-size: 13px; }
.lod-path { overflow: hidden; margin: 8px 0; color: #9ca3af; font-size: 11px; text-overflow: ellipsis; white-space: nowrap; }
.file-input { width: 100%; font-size: 12px; }
.review-row { padding: 12px 0; border-bottom: 1px solid #f3f4f6; }
.review-row > div { display: flex; gap: 8px; flex: 1; }
@media (max-width: 900px) { .lod-grid, .info-grid { grid-template-columns: 1fr; } .page-heading { gap: 12px; flex-direction: column; } }
</style>
