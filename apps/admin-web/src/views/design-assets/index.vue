<template>
  <section class="ops-page">
    <el-alert v-if="errorMessage" :title="errorMessage" type="error" show-icon :closable="false" />
    <div class="content-panel filter-panel">
      <div class="status-tabs">
        <button
          v-for="tab in tabs"
          :key="tab.value"
          class="status-tab"
          :class="{ active: statusFilter === tab.value }"
          @click="statusFilter = tab.value"
        >
          {{ tab.label }} <span class="tab-count">{{ countFor(tab.value) }}</span>
        </button>
      </div>
      <div class="filter-bar">
        <el-input v-model="keyword" clearable placeholder="搜索名称或编码" size="small" style="width: 260px" />
        <el-select v-model="category" clearable placeholder="语义类别" size="small" style="width: 150px">
          <el-option v-for="item in categories" :key="item" :label="item" :value="item" />
        </el-select>
        <el-button type="primary" size="small" @click="createVisible = true">新建设计资产</el-button>
      </div>
    </div>

    <div class="content-panel">
      <el-table :data="filteredAssets" v-loading="loading" class="data-table" empty-text="暂无设计资产">
        <el-table-column label="资产" min-width="230">
          <template #default="{ row }">
            <router-link class="asset-name" :to="`/admin/design-assets/${row.id}`">{{ row.name }}</router-link>
            <div class="muted code-text">{{ row.code }} · {{ row.semantic_category }}</div>
          </template>
        </el-table-column>
        <el-table-column label="交付文件" min-width="190">
          <template #default="{ row }">
            <span v-for="purpose in purposes" :key="purpose" class="lod-chip" :class="{ ready: !row.missing_purposes.includes(purpose) }">
              {{ purposeLabel(purpose) }}
            </span>
          </template>
        </el-table-column>
        <el-table-column label="审核" width="160">
          <template #default="{ row }">
            <div>{{ qualityLabel(row.quality_status) }}</div>
            <div v-if="row.activation_issue" class="muted">{{ row.activation_issue.message }}</div>
          </template>
        </el-table-column>
        <el-table-column label="状态" width="110">
          <template #default="{ row }"><span class="status-tag" :class="`status-${row.status}`">{{ statusLabel(row.status) }}</span></template>
        </el-table-column>
        <el-table-column label="版本" width="110">
          <template #default="{ row }">{{ row.working_content_version || "—" }}</template>
        </el-table-column>
        <el-table-column label="操作" width="150" fixed="right">
          <template #default="{ row }">
            <div class="action-buttons">
              <el-button link type="primary" size="small" @click="router.push(`/admin/design-assets/${row.id}`)">查看详情</el-button>
              <el-button link type="danger" size="small" @click="removeAsset(row)">删除</el-button>
            </div>
          </template>
        </el-table-column>
      </el-table>
      <div class="table-footer"><span class="footer-total">共 {{ filteredAssets.length }} 条</span></div>
    </div>

    <el-dialog v-model="createVisible" title="新建设计资产" width="680px" class="design-asset-create-dialog" @closed="resetCreateForm">
      <el-form label-width="100px">
        <el-form-item label="资产编码"><el-input v-model="form.code" placeholder="例如 sofa-modern-01" /></el-form-item>
        <el-form-item label="名称"><el-input v-model="form.name" /></el-form-item>
        <el-form-item label="语义类别"><el-input v-model="form.semantic_category" placeholder="sofa / bed / table" /></el-form-item>
        <div class="form-grid">
          <div class="dimension-field">
            <label for="asset-width">宽(mm)</label>
            <el-input-number id="asset-width" v-model="form.width_mm" :min="1" controls-position="right" />
          </div>
          <div class="dimension-field">
            <label for="asset-depth">深(mm)</label>
            <el-input-number id="asset-depth" v-model="form.depth_mm" :min="1" controls-position="right" />
          </div>
          <div class="dimension-field">
            <label for="asset-height">高(mm)</label>
            <el-input-number id="asset-height" v-model="form.height_mm" :min="1" controls-position="right" />
          </div>
        </div>
        <el-form-item label="素材来源"><el-input v-model="form.source_uri" placeholder="素材来源地址或内部登记位置" /></el-form-item>
        <el-form-item label="交付文件">
          <div class="delivery-upload-grid">
            <div v-for="purpose in purposes" :key="purpose" class="delivery-upload-field">
              <div class="delivery-upload-label"><strong>{{ purposeLabel(purpose) }}</strong><span>{{ fileHint(purpose) }}</span></div>
              <input type="file" :accept="fileAccept(purpose)" @change="selectDeliveryFile(purpose, $event)" />
              <div class="selected-file">{{ deliveryFiles[purpose]?.name || "请选择文件" }}</div>
            </div>
          </div>
          <div class="upload-help">三个交付文件均需上传，创建后会自动写入同一内容版本。</div>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="createVisible = false">取消</el-button>
        <el-button type="primary" :loading="creating" @click="createAsset">创建草稿</el-button>
      </template>
    </el-dialog>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref, watch } from "vue";
import { ElMessageBox } from "element-plus";
import { useRouter } from "vue-router";
import { createDesignAsset, deleteDesignAsset, getErrorMessage, listDesignAssets, uploadDesignAssetLod, type CreateDesignAssetRequest, type DesignAsset, type DesignAssetLod } from "../../api/client";

const router = useRouter();
const assets = ref<DesignAsset[]>([]);
const loading = ref(false);
const creating = ref(false);
const errorMessage = ref("");
const keyword = ref("");
const category = ref("");
const statusFilter = ref("");
const createVisible = ref(false);
type DeliveryPurpose = DesignAssetLod["purpose"];
const purposes: DeliveryPurpose[] = ["plan_2d", "preview", "render"];
const deliveryFiles = ref<Record<DeliveryPurpose, File | null>>({ plan_2d: null, preview: null, render: null });
const tabs = [
  { value: "", label: "全部" },
  { value: "draft", label: "草稿" },
  { value: "active", label: "已发布" },
  { value: "retired", label: "已退役" },
  { value: "blocked", label: "已阻断" },
];
const form = ref<CreateDesignAssetRequest>({ code: "", name: "", semantic_category: "", width_mm: null, depth_mm: null, height_mm: null, source_uri: "" });
const categories = computed(() => [...new Set(assets.value.map((item) => item.semantic_category))].sort());
const filteredAssets = computed(() => assets.value.filter((item) => {
  const search = keyword.value.trim().toLowerCase();
  return (!search || item.name.toLowerCase().includes(search) || item.code.toLowerCase().includes(search))
    && (!category.value || item.semantic_category === category.value)
    && (!statusFilter.value || item.status === statusFilter.value);
}));

function countFor(status: string) { return status ? assets.value.filter((item) => item.status === status).length : assets.value.length; }
function purposeLabel(purpose: string) { return purpose === "plan_2d" ? "2D" : purpose === "preview" ? "预览3D" : "渲染3D"; }
function fileHint(purpose: DeliveryPurpose) { return purpose === "plan_2d" ? "PNG/WebP" : "GLB"; }
function fileAccept(purpose: DeliveryPurpose) { return purpose === "plan_2d" ? "image/png,image/webp" : ".glb,model/gltf-binary"; }
function statusLabel(status: string) { return ({ draft: "草稿", active: "已发布", retired: "已退役", blocked: "已阻断" } as Record<string, string>)[status] || status; }
function qualityLabel(status: string) { return ({ pending: "质量待审", passed: "质量通过", failed: "质量失败" } as Record<string, string>)[status] || status; }
function selectDeliveryFile(purpose: DeliveryPurpose, event: Event) {
  deliveryFiles.value[purpose] = (event.target as HTMLInputElement).files?.[0] || null;
}
function resetCreateForm() {
  form.value = { code: "", name: "", semantic_category: "", width_mm: null, depth_mm: null, height_mm: null, source_uri: "" };
  deliveryFiles.value = { plan_2d: null, preview: null, render: null };
}
async function load() {
  loading.value = true;
  try { assets.value = await listDesignAssets(); errorMessage.value = ""; } catch (error) { errorMessage.value = getErrorMessage(error, "设计资产加载失败"); } finally { loading.value = false; }
}
async function removeAsset(asset: DesignAsset) {
  try {
    await ElMessageBox.confirm(
      `确定删除设计资产「${asset.name}」吗？删除后将从列表隐藏，已发布资产需要先退役。`,
      "删除设计资产",
      { confirmButtonText: "确认删除", cancelButtonText: "取消", type: "warning" },
    );
  } catch { return; }
  loading.value = true;
  try {
    await deleteDesignAsset(asset.id);
    assets.value = assets.value.filter((item) => item.id !== asset.id);
  } catch (error) { errorMessage.value = getErrorMessage(error, "删除失败"); } finally { loading.value = false; }
}
async function createAsset() {
  if (!form.value.code || !form.value.name || !form.value.semantic_category || !form.value.source_uri?.trim()) {
    errorMessage.value = "请填写编码、名称、语义类别和素材来源";
    return;
  }
  const missingFiles = purposes.filter((purpose) => !deliveryFiles.value[purpose]);
  if (missingFiles.length) { errorMessage.value = `请上传${missingFiles.map(purposeLabel).join("、")}交付文件`; return; }
  creating.value = true;
  let createdAsset: DesignAsset | null = null;
  try {
    const width = Number(form.value.width_mm || 0) / 1000;
    const depth = Number(form.value.depth_mm || 0) / 1000;
    const height = Number(form.value.height_mm || 0) / 1000;
    createdAsset = await createDesignAsset({
      ...form.value,
      canonical_frame_version: 1,
      canonical_forward_axis: "+X",
      source_to_canonical_matrix_json: [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1],
      canonical_bounds_json: { min_m: [0, 0, 0], max_m: [width, depth, height] },
    });
    if (!createdAsset.version) throw new Error("资产版本创建失败");
    let uploadedAsset = createdAsset;
    for (const purpose of purposes) {
      uploadedAsset = await uploadDesignAssetLod(
        createdAsset.id,
        createdAsset.version.id,
        purpose,
        deliveryFiles.value[purpose]!,
      );
    }
    assets.value = [uploadedAsset, ...assets.value.filter((item) => item.id !== uploadedAsset.id)];
    createVisible.value = false;
    await router.push(`/admin/design-assets/${uploadedAsset.id}`);
  } catch (error) {
    if (createdAsset) {
      createVisible.value = false;
      errorMessage.value = `资产已创建，但交付文件上传未完成：${getErrorMessage(error, "请进入详情页补传")}`;
      try { assets.value = await listDesignAssets(); } catch { /* 保留上传错误提示 */ }
    } else {
      errorMessage.value = getErrorMessage(error, "创建失败");
    }
  } finally { creating.value = false; }
}
watch([keyword, category, statusFilter], () => undefined);
onMounted(load);
</script>

<style scoped>
.asset-name { color: var(--color-primary); font-weight: 600; text-decoration: none; }
.lod-chip { display: inline-block; margin-right: 5px; padding: 2px 6px; color: #9ca3af; border: 1px solid #e5e7eb; border-radius: 4px; font-size: 12px; }
.lod-chip.ready { color: #15803d; border-color: #bbf7d0; background: #f0fdf4; }
.status-draft { color: #a16207; background: #fef9c3; }
.status-active { color: #15803d; background: #dcfce7; }
.status-retired, .status-blocked { color: #6b7280; background: #f3f4f6; }
.action-buttons { display: flex; align-items: center; gap: 4px; }
.form-grid { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 16px; margin-bottom: 18px; }
.dimension-field { min-width: 0; }
.dimension-field label { display: block; margin-bottom: 7px; color: var(--color-text-body); font-size: 14px; line-height: 1.2; }
.dimension-field :deep(.el-input-number) { width: 100%; }
.delivery-upload-grid { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 10px; width: 100%; }
.delivery-upload-field { min-width: 0; padding: 10px; border: 1px solid #e5e7eb; border-radius: 8px; background: #fafafa; }
.delivery-upload-label { display: flex; justify-content: space-between; gap: 8px; margin-bottom: 8px; color: var(--color-text-body); font-size: 12px; }
.delivery-upload-label span { color: #9ca3af; }
.delivery-upload-field input { width: 100%; max-width: 100%; font-size: 12px; }
.selected-file { overflow: hidden; margin-top: 6px; color: #6b7280; font-size: 11px; text-overflow: ellipsis; white-space: nowrap; }
.upload-help { margin-top: 8px; color: #9ca3af; font-size: 12px; line-height: 1.5; }
.design-asset-create-dialog :deep(.el-dialog__body) { padding-top: 4px; padding-bottom: 8px; }
@media (max-width: 620px) {
  .form-grid, .delivery-upload-grid { grid-template-columns: 1fr; gap: 8px; }
}
</style>
