<template>
  <section class="ops-page">
    <el-alert
      v-if="errorMessage"
      :title="errorMessage"
      type="error"
      show-icon
      @close="errorMessage = ''"
    />
    <el-alert
      v-if="successMessage"
      :title="successMessage"
      type="success"
      show-icon
      @close="successMessage = ''"
    />

    <section class="content-panel filter-panel">
      <div class="status-tabs">
        <button
          v-for="tab in statusTabs"
          :key="tab.value"
          type="button"
          class="status-tab"
          :class="{ active: statusFilter === tab.value }"
          @click="statusFilter = tab.value"
        >
          {{ tab.label }} <span class="tab-count">{{ countForStatus(tab.value) }}</span>
        </button>
      </div>
      <div class="filter-bar">
        <el-input
          v-model="keyword"
          clearable
          placeholder="搜索名称或编码"
          size="small"
          style="width: 240px"
        />
        <el-select
          v-model="categoryFilter"
          clearable
          placeholder="全部类别"
          size="small"
          style="width: 160px"
        >
          <el-option
            v-for="item in categories"
            :key="item.code"
            :label="item.supports_3d_binding ? `${item.label}（${item.space_group}）` : item.label"
            :value="item.code"
          />
        </el-select>
        <el-select
          v-model="sourceFilter"
          clearable
          placeholder="全部来源"
          size="small"
          style="width: 130px"
        >
          <el-option label="内置家具" value="builtin" />
          <el-option label="人工上传" value="custom" />
        </el-select>
        <el-select
          v-model="linkFilter"
          clearable
          placeholder="3D 关联"
          size="small"
          style="width: 140px"
        >
          <el-option label="已关联 3D" value="linked" />
          <el-option label="未关联 3D" value="unlinked" />
        </el-select>
        <el-button
          v-if="canWrite"
          class="create-button"
          type="primary"
          size="small"
          data-testid="open-create-btn"
          @click="openCreateDrawer"
        >
          + 上传 2D 家具
        </el-button>
      </div>
    </section>

    <section class="content-panel">
      <el-table
        v-loading="loading"
        :data="pagedItems"
        class="data-table"
        :empty-text="hasActiveFilters ? '没有找到匹配的 2D 家具' : '暂无 2D 家具'"
      >
        <el-table-column label="家具" min-width="220">
          <template #default="{ row }">
            <div class="furniture-cell">
              <button
                type="button"
                class="thumb-button"
                @click="openPreviewModal(row)"
              >
                <img v-if="row.image_url" :src="row.image_url" :alt="row.name" class="thumb-image" />
                <svg v-else class="thumb-svg" :viewBox="vectorViewBox(row.width_mm, row.depth_mm)">
                  <template v-for="shape in vectorSymbolFor(row).nodes" :key="shape.key">
                    <rect
                      v-if="shape.kind === 'rect'"
                      :x="shape.x"
                      :y="shape.y"
                      :width="shape.width"
                      :height="shape.height"
                      :rx="shape.rx"
                      :ry="shape.rx"
                      :fill="shape.fill"
                      :stroke="vectorSymbolFor(row).ink"
                      :stroke-width="shape.strokeWidth"
                    />
                    <line
                      v-else-if="shape.kind === 'line'"
                      :x1="shape.x1"
                      :y1="shape.y1"
                      :x2="shape.x2"
                      :y2="shape.y2"
                      :stroke="vectorSymbolFor(row).ink"
                      :stroke-width="shape.strokeWidth"
                    />
                    <circle
                      v-else-if="shape.kind === 'circle'"
                      :cx="shape.cx"
                      :cy="shape.cy"
                      :r="shape.r"
                      :fill="shape.fill"
                      :stroke="vectorSymbolFor(row).ink"
                      :stroke-width="shape.strokeWidth"
                    />
                    <ellipse
                      v-else-if="shape.kind === 'ellipse'"
                      :cx="shape.cx"
                      :cy="shape.cy"
                      :rx="shape.rx"
                      :ry="shape.ry"
                      :fill="shape.fill"
                      :stroke="vectorSymbolFor(row).ink"
                      :stroke-width="shape.strokeWidth"
                    />
                    <polygon
                      v-else-if="shape.kind === 'polyline' && shape.closed"
                      :points="shape.points"
                      :fill="shape.fill"
                      :stroke="vectorSymbolFor(row).ink"
                      :stroke-width="shape.strokeWidth"
                    />
                    <polyline
                      v-else-if="shape.kind === 'polyline'"
                      :points="shape.points"
                      fill="none"
                      :stroke="vectorSymbolFor(row).ink"
                      :stroke-width="shape.strokeWidth"
                    />
                  </template>
                </svg>
              </button>
              <div class="furniture-meta">
                <div class="name-row">
                  <button
                    type="button"
                    class="name-button"
                    @click="openPreviewModal(row)"
                  >
                    {{ row.name }}
                  </button>
                  <el-tag
                    v-if="row.source_kind === 'builtin'"
                    size="small"
                    type="info"
                    effect="plain"
                  >
                    内置
                  </el-tag>
                </div>
                <span class="mono-sub">{{ row.code }}</span>
              </div>
            </div>
          </template>
        </el-table-column>

        <el-table-column label="类别 / 空间" min-width="150">
          <template #default="{ row }">
            <el-tag v-if="row.semantic_category === 'soft-decor'" size="small" type="info">
              软装 · 跳过控制图
            </el-tag>
            <span v-else>
              {{ row.semantic_label }}
              <span class="muted">· {{ row.space_group }}</span>
            </span>
          </template>
        </el-table-column>

        <el-table-column label="尺寸 (mm)" min-width="210">
          <template #default="{ row }">
            <div class="size-cell">
              <span class="mono-text">{{ row.width_mm }} × {{ row.depth_mm }} × {{ row.height_mm }}</span>
              <el-tag size="small" type="info" effect="plain">
                {{ row.resize_mode === "free" ? "自由拉伸" : "等比" }}
              </el-tag>
            </div>
          </template>
        </el-table-column>

        <el-table-column label="关联 3D 家具" min-width="180">
          <template #default="{ row }">
            <span v-if="row.semantic_category === 'soft-decor' || row.semantic_category === 'rug'" class="muted">—</span>
            <div v-else-if="row.linked_asset" class="linked-asset">
              <span class="linked-name">{{ row.linked_asset.name }}</span>
              <span class="mono-sub">{{ row.linked_asset.code }}</span>
            </div>
            <span v-else class="muted">自动匹配</span>
          </template>
        </el-table-column>

        <el-table-column label="状态" width="110">
          <template #default="{ row }">
            <el-tag size="small" :type="statusTagType(row.status)">
              {{ statusLabel(row.status) }}
            </el-tag>
          </template>
        </el-table-column>

        <el-table-column v-if="canWrite || canPublish" label="操作" width="190" align="right">
          <template #default="{ row }">
            <div class="row-actions">
              <el-button
                v-if="canWrite"
                link
                type="primary"
                size="small"
                @click="openEditDrawer(row)"
              >
                编辑
              </el-button>
              <el-button
                v-if="canPublish && row.status !== 'active'"
                link
                type="primary"
                size="small"
                @click="handlePublish(row)"
              >
                发布
              </el-button>
              <el-button
                v-if="canPublish && row.status === 'active'"
                link
                size="small"
                @click="handleRetire(row)"
              >
                下线
              </el-button>
              <el-button
                v-if="canWrite && row.source_kind !== 'builtin'"
                link
                type="danger"
                size="small"
                :disabled="row.status === 'active'"
                data-testid="delete-item-btn"
                @click="handleDelete(row)"
              >
                删除
              </el-button>
            </div>
          </template>
        </el-table-column>
      </el-table>
      <div class="table-footer">
        <span class="footer-total">
          {{ hasActiveFilters
            ? `筛选结果 ${filteredItems.length} 条 · 全部家具 ${items.length} 条`
            : `共 ${items.length} 条` }}
        </span>
        <div class="table-footer-actions">
          <el-button
            v-if="hasActiveFilters"
            link
            type="primary"
            size="small"
            data-testid="reset-filters-btn"
            @click="resetFilters"
          >
            清空筛选条件
          </el-button>
          <el-pagination
            v-if="filteredItems.length > 0"
            v-model:current-page="currentPage"
            v-model:page-size="pageSize"
            class="plan-furniture-pagination"
            :page-sizes="[10, 20, 50, 100]"
            :total="filteredItems.length"
            background
            layout="total, sizes, prev, pager, next"
            size="small"
          />
        </div>
      </div>
    </section>

    <!-- 快速靠墙预览弹窗 -->
    <el-dialog
      v-model="previewVisible"
      :title="previewTarget ? `${previewTarget.name} (${previewTarget.code})` : '俯视图预览'"
      width="460px"
    >
      <div v-if="previewTarget" class="quick-preview">
        <div class="calibration-stage">
          <div class="wall-back-bar">↑ 靠墙背侧 (y = 0)</div>
          <img
            v-if="previewTarget.image_url"
            :src="previewTarget.image_url"
            :alt="previewTarget.name"
            class="quick-preview-image"
          />
          <svg
            v-else
            class="quick-preview-svg"
            :viewBox="vectorViewBox(previewTarget.width_mm, previewTarget.depth_mm)"
          >
            <template v-for="shape in vectorSymbolFor(previewTarget).nodes" :key="shape.key">
              <rect
                v-if="shape.kind === 'rect'"
                :x="shape.x"
                :y="shape.y"
                :width="shape.width"
                :height="shape.height"
                :rx="shape.rx"
                :ry="shape.rx"
                :fill="shape.fill"
                :stroke="vectorSymbolFor(previewTarget).ink"
                :stroke-width="shape.strokeWidth"
              />
              <line
                v-else-if="shape.kind === 'line'"
                :x1="shape.x1"
                :y1="shape.y1"
                :x2="shape.x2"
                :y2="shape.y2"
                :stroke="vectorSymbolFor(previewTarget).ink"
                :stroke-width="shape.strokeWidth"
              />
              <circle
                v-else-if="shape.kind === 'circle'"
                :cx="shape.cx"
                :cy="shape.cy"
                :r="shape.r"
                :fill="shape.fill"
                :stroke="vectorSymbolFor(previewTarget).ink"
                :stroke-width="shape.strokeWidth"
              />
              <ellipse
                v-else-if="shape.kind === 'ellipse'"
                :cx="shape.cx"
                :cy="shape.cy"
                :rx="shape.rx"
                :ry="shape.ry"
                :fill="shape.fill"
                :stroke="vectorSymbolFor(previewTarget).ink"
                :stroke-width="shape.strokeWidth"
              />
              <polygon
                v-else-if="shape.kind === 'polyline' && shape.closed"
                :points="shape.points"
                :fill="shape.fill"
                :stroke="vectorSymbolFor(previewTarget).ink"
                :stroke-width="shape.strokeWidth"
              />
              <polyline
                v-else-if="shape.kind === 'polyline'"
                :points="shape.points"
                fill="none"
                :stroke="vectorSymbolFor(previewTarget).ink"
                :stroke-width="shape.strokeWidth"
              />
            </template>
          </svg>
        </div>
        <div class="quick-preview-meta">
          <span>{{ previewTarget.semantic_label }} · {{ previewTarget.space_group }}</span>
          <span class="mono-text">
            {{ previewTarget.width_mm }} × {{ previewTarget.depth_mm }} × {{ previewTarget.height_mm }} mm
          </span>
          <span>{{ previewTarget.resize_mode === "free" ? "自由拉伸" : "等比例拉伸" }}</span>
          <span v-if="previewTarget.linked_asset">
            3D：{{ previewTarget.linked_asset.code }} {{ previewTarget.linked_asset.name }}
          </span>
        </div>
      </div>
    </el-dialog>

    <!-- 上传 / 编辑抽屉 -->
    <el-drawer
      v-model="drawerVisible"
      :title="editingItem ? `编辑 2D 家具（${editingItem.code}）` : '上传 2D 家具'"
      size="760px"
      destroy-on-close
    >
      <div class="drawer-grid">
        <div class="drawer-form">
          <!-- 1. 2D 俯视图 -->
          <div class="form-block">
            <div class="block-header">
              <span class="block-title">1. 2D 俯视图</span>
              <el-button
                v-if="isEditingBuiltin && form.image_object_path"
                link
                type="primary"
                size="small"
                data-testid="restore-builtin-vector-btn"
                @click="restoreBuiltinVector"
              >
                恢复默认线稿
              </el-button>
              <span v-else class="muted">透明 PNG / WebP（≤10 MiB）</span>
            </div>
            <label class="upload-dropzone" :class="{ uploading: imageUploading }">
              <input
                type="file"
                accept=".png,.webp,image/png,image/webp"
                class="hidden-file-input"
                :disabled="imageUploading"
                @change="onFileSelected"
              />
              <span class="upload-cta">{{ imageUploading ? "正在裁边并生成 WebP…" : isEditingBuiltin && !form.image_object_path ? "上传自定义图片覆盖内置线稿（可选）" : "点击或拖拽上传图片" }}</span>
              <span class="mono-sub">{{ uploadedFileName || (form.image_object_path ? "已就绪（点击替换）" : isEditingBuiltin ? "当前使用参数化 CAD 线稿" : "自动裁白边并归一化 768px WebP") }}</span>
            </label>
          </div>

          <!-- 2. 名称与类别 -->
          <div class="form-block">
            <div class="block-header">
              <span class="block-title">2. 名称与类别</span>
              <el-tag v-if="selectedCategoryMeta" size="small" type="info" effect="plain">
                归类：{{ selectedCategoryMeta.space_group }}
              </el-tag>
            </div>
            <div class="two-col">
              <el-input
                v-model="form.name"
                maxlength="64"
                placeholder="家具名称"
                data-testid="furniture-name-input"
              />
              <el-select
                v-model="form.semantic_category"
                :disabled="isEditingBuiltin"
                placeholder="选择类别"
                data-testid="furniture-category-select"
                @change="onCategoryChange"
              >
                <el-option
                  v-for="item in categories"
                  :key="item.code"
                  :label="item.supports_3d_binding ? `${item.label}（${item.space_group}）` : item.label"
                  :value="item.code"
                />
              </el-select>
            </div>
          </div>

          <!-- 3. 尺寸 (mm) -->
          <div class="form-block">
            <div class="block-header">
              <span class="block-title">3. 尺寸 (mm)</span>
              <el-tag v-if="sizeSourceLabel" size="small" type="info" effect="plain">
                {{ sizeSourceLabel }}
              </el-tag>
            </div>
            <div class="three-col">
              <label class="dim-field">
                <span class="dim-label">宽 W</span>
                <el-input-number
                  v-model="form.width_mm"
                  :min="100"
                  :max="10000"
                  :step="50"
                  controls-position="right"
                  @change="sizeSourceLabel = '手动微调'"
                />
              </label>
              <label class="dim-field">
                <span class="dim-label">深 D</span>
                <el-input-number
                  v-model="form.depth_mm"
                  :min="10"
                  :max="10000"
                  :step="50"
                  controls-position="right"
                  @change="sizeSourceLabel = '手动微调'"
                />
              </label>
              <label class="dim-field">
                <span class="dim-label">高 H</span>
                <el-input-number
                  v-model="form.height_mm"
                  :min="10"
                  :max="4000"
                  :step="50"
                  controls-position="right"
                  @change="sizeSourceLabel = '手动微调'"
                />
              </label>
            </div>
          </div>

          <!-- 4. 布局拉伸方式（独立参数） -->
          <div class="form-block">
            <div class="block-header">
              <span class="block-title">4. 布局拉伸方式</span>
            </div>
            <div class="segmented-control">
              <button
                type="button"
                class="segmented-btn"
                :class="{ active: form.resize_mode === 'proportional' }"
                data-testid="resize-mode-proportional"
                @click="form.resize_mode = 'proportional'"
              >
                等比例拉伸
              </button>
              <button
                type="button"
                class="segmented-btn"
                :class="{ active: form.resize_mode === 'free' }"
                data-testid="resize-mode-free"
                @click="form.resize_mode = 'free'"
              >
                自由拉伸
              </button>
            </div>
          </div>

          <!-- 可选：关联 3D 家具 -->
          <div class="form-block asset-bind-box">
            <div class="block-header">
              <span class="block-title">关联 3D 家具（可选）</span>
              <span v-if="form.design_asset_id" class="synced-hint">已同步 3D 尺寸</span>
            </div>
            <el-select
              v-model="form.design_asset_id"
              clearable
              filterable
              :disabled="!canBind3d"
              :placeholder="canBind3d ? '不关联（出图按类别自动匹配）' : '软装类别无需关联 3D 家具'"
              style="width: 100%"
              data-testid="linked-3d-select"
              @change="onLinked3dChange"
            >
              <el-option
                v-for="asset in eligible3dAssets"
                :key="asset.id"
                :label="`${asset.code} · ${asset.name} (${formatAssetDims(asset)})`"
                :value="asset.id"
              />
            </el-select>
          </div>
        </div>

        <!-- 右栏：靠墙朝向校准预览 -->
        <div class="drawer-preview">
          <div class="block-header">
            <span class="block-title">靠墙朝向预览</span>
            <span class="mono-sub">{{ form.width_mm }} × {{ form.depth_mm }} mm</span>
          </div>
          <div class="calibration-stage large">
            <div class="wall-back-bar">↑ 靠墙背侧 (y = 0)</div>
            <div v-if="form.image_url || isEditingBuiltin" class="calibration-box" :style="calibrationBoxStyle">
              <img
                v-if="form.image_url"
                :src="form.image_url"
                :alt="form.name || '预览'"
                class="calibration-image"
                :class="{ free: form.resize_mode === 'free' }"
              />
              <svg
                v-else
                class="calibration-svg"
                :viewBox="`0 0 ${Math.max(100, form.width_mm)} ${Math.max(10, form.depth_mm)}`"
                preserveAspectRatio="none"
              >
                <template v-for="shape in formVectorSymbol.nodes" :key="shape.key">
                  <rect
                    v-if="shape.kind === 'rect'"
                    :x="shape.x"
                    :y="shape.y"
                    :width="shape.width"
                    :height="shape.height"
                    :rx="shape.rx"
                    :ry="shape.rx"
                    :fill="shape.fill"
                    :stroke="formVectorSymbol.ink"
                    :stroke-width="shape.strokeWidth"
                  />
                  <line
                    v-else-if="shape.kind === 'line'"
                    :x1="shape.x1"
                    :y1="shape.y1"
                    :x2="shape.x2"
                    :y2="shape.y2"
                    :stroke="formVectorSymbol.ink"
                    :stroke-width="shape.strokeWidth"
                  />
                  <circle
                    v-else-if="shape.kind === 'circle'"
                    :cx="shape.cx"
                    :cy="shape.cy"
                    :r="shape.r"
                    :fill="shape.fill"
                    :stroke="formVectorSymbol.ink"
                    :stroke-width="shape.strokeWidth"
                  />
                  <ellipse
                    v-else-if="shape.kind === 'ellipse'"
                    :cx="shape.cx"
                    :cy="shape.cy"
                    :rx="shape.rx"
                    :ry="shape.ry"
                    :fill="shape.fill"
                    :stroke="formVectorSymbol.ink"
                    :stroke-width="shape.strokeWidth"
                  />
                  <polygon
                    v-else-if="shape.kind === 'polyline' && shape.closed"
                    :points="shape.points"
                    :fill="shape.fill"
                    :stroke="formVectorSymbol.ink"
                    :stroke-width="shape.strokeWidth"
                  />
                  <polyline
                    v-else-if="shape.kind === 'polyline'"
                    :points="shape.points"
                    fill="none"
                    :stroke="formVectorSymbol.ink"
                    :stroke-width="shape.strokeWidth"
                  />
                </template>
              </svg>
              <span class="dim-badge bottom">{{ form.width_mm }} mm</span>
              <span class="dim-badge right">{{ form.depth_mm }} mm</span>
            </div>
            <span v-else class="muted">上传图片后显示靠墙校准预览</span>
          </div>
          <div v-if="form.image_object_path" class="pipeline-tags">
            <el-tag size="small" type="success" effect="plain">透明通道正常</el-tag>
            <el-tag size="small" type="success" effect="plain">
              {{ imageTrimmed ? "白边已自动裁切" : "主体紧贴边界" }}
            </el-tag>
            <el-tag size="small" type="success" effect="plain">
              768px WebP ({{ form.image_width_px }}×{{ form.image_height_px }})
            </el-tag>
          </div>
          <div v-else-if="isEditingBuiltin" class="pipeline-tags">
            <el-tag size="small" type="info" effect="plain">内置参数化矢量</el-tag>
            <el-tag size="small" type="info" effect="plain">双端实时重绘</el-tag>
          </div>
        </div>
      </div>

      <template #footer>
        <div class="drawer-footer">
          <el-button @click="drawerVisible = false">取消</el-button>
          <div class="drawer-footer-actions">
            <el-button :loading="submitting" @click="submitForm(false)">
              {{ editingItem ? "保存修改" : "保存草稿" }}
            </el-button>
            <el-button
              v-if="!editingItem && canPublish"
              type="primary"
              :loading="submitting"
              data-testid="submit-publish-btn"
              @click="submitForm(true)"
            >
              保存并发布
            </el-button>
          </div>
        </div>
      </template>
    </el-drawer>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from "vue";
import { ElMessageBox } from "element-plus";
import { furnitureSvgNodes, isWallMounted } from "@tonycc/plan-editor";
import {
  getErrorMessage,
  listDesignAssets,
  type DesignAsset,
} from "../../api/client";
import {
  createPlanFurnitureItem,
  deletePlanFurnitureItem,
  listPlanFurnitureCategories,
  listPlanFurnitureItems,
  publishPlanFurnitureItem,
  retirePlanFurnitureItem,
  updatePlanFurnitureItem,
  uploadPlanFurnitureImage,
  type PlanFurnitureCategoryOption,
  type PlanFurnitureItemView,
  type PlanFurnitureResizeMode,
} from "../../api/planFurniture";
import { useLocalPagination } from "../../composables/useLocalPagination";
import { useIdentityStore } from "../../stores/identity";

defineOptions({ name: "PlanFurnitureIndexView" });

const identity = useIdentityStore();
const canWrite = computed(() => identity.hasPermission("design_asset:write"));
const canPublish = computed(() => identity.hasPermission("design_asset:publish"));

const loading = ref(false);
const errorMessage = ref("");
const successMessage = ref("");

const items = ref<PlanFurnitureItemView[]>([]);
const categories = ref<PlanFurnitureCategoryOption[]>([]);
const active3dAssets = ref<DesignAsset[]>([]);

const statusFilter = ref<string>("all");
const keyword = ref("");
const categoryFilter = ref<string>("");
const sourceFilter = ref<string>("");
const linkFilter = ref<string>("");

const statusTabs = [
  { value: "all", label: "全部" },
  { value: "active", label: "已发布" },
  { value: "draft", label: "草稿" },
  { value: "retired", label: "已下线" },
];

const hasActiveFilters = computed(
  () =>
    statusFilter.value !== "all" ||
    Boolean(keyword.value.trim()) ||
    Boolean(categoryFilter.value) ||
    Boolean(sourceFilter.value) ||
    Boolean(linkFilter.value),
);

const filteredItems = computed(() => {
  const needle = keyword.value.trim().toLowerCase();
  return items.value.filter((item) => {
    if (statusFilter.value !== "all" && item.status !== statusFilter.value) return false;
    if (categoryFilter.value && item.semantic_category !== categoryFilter.value) return false;
    if (sourceFilter.value && item.source_kind !== sourceFilter.value) return false;
    if (linkFilter.value === "linked" && !item.design_asset_id) return false;
    if (linkFilter.value === "unlinked" && item.design_asset_id) return false;
    if (
      needle &&
      !item.name.toLowerCase().includes(needle) &&
      !item.code.toLowerCase().includes(needle)
    ) {
      return false;
    }
    return true;
  });
});

const { currentPage, pageSize, pagedItems } = useLocalPagination(
  filteredItems,
  [statusFilter, keyword, categoryFilter, sourceFilter, linkFilter],
);

function resetFilters() {
  statusFilter.value = "all";
  keyword.value = "";
  categoryFilter.value = "";
  sourceFilter.value = "";
  linkFilter.value = "";
}

function vectorViewBox(widthMm: number, depthMm: number): string {
  const w = Math.max(100, widthMm || 100);
  const d = Math.max(10, depthMm || 100);
  const pad = Math.round(Math.max(w, d) * 0.12);
  return `${-pad} ${-pad} ${w + pad * 2} ${d + pad * 2}`;
}

function vectorSymbolFor(row: Pick<PlanFurnitureItemView, "semantic_category" | "width_mm" | "depth_mm" | "preset_id">) {
  return furnitureSvgNodes({
    categoryId: row.semantic_category,
    width: Math.max(100, row.width_mm || 100),
    depth: Math.max(10, row.depth_mm || 100),
    presetId: row.preset_id,
  });
}

function countForStatus(status: string): number {
  if (status === "all") return items.value.length;
  return items.value.filter((item) => item.status === status).length;
}

function statusLabel(status: string): string {
  return ({ active: "已发布", draft: "草稿", retired: "已下线" }[status] || status);
}

function statusTagType(status: string): "success" | "warning" | "info" {
  if (status === "active") return "success";
  if (status === "draft") return "warning";
  return "info";
}

function formatAssetDims(asset: DesignAsset): string {
  const w = asset.version?.width_mm ? Math.round(asset.version.width_mm) : "?";
  const d = asset.version?.depth_mm ? Math.round(asset.version.depth_mm) : "?";
  const h = asset.version?.height_mm ? Math.round(asset.version.height_mm) : "?";
  return `${w}×${d}×${h}`;
}

// 快速预览弹窗
const previewVisible = ref(false);
const previewTarget = ref<PlanFurnitureItemView | null>(null);
function openPreviewModal(row: PlanFurnitureItemView) {
  previewTarget.value = row;
  previewVisible.value = true;
}

// 上传 / 编辑抽屉
const drawerVisible = ref(false);
const editingItem = ref<PlanFurnitureItemView | null>(null);
const imageUploading = ref(false);
const submitting = ref(false);
const uploadedFileName = ref("");
const imageTrimmed = ref(true);
const sizeSourceLabel = ref("");

const form = reactive<{
  name: string;
  semantic_category: string;
  width_mm: number;
  depth_mm: number;
  height_mm: number;
  resize_mode: PlanFurnitureResizeMode;
  design_asset_id: string | null;
  image_object_path: string;
  image_content_hash: string;
  image_byte_size: number;
  image_width_px: number;
  image_height_px: number;
  image_url: string;
}>({
  name: "",
  semantic_category: "sofa",
  width_mm: 2400,
  depth_mm: 950,
  height_mm: 850,
  resize_mode: "proportional",
  design_asset_id: null,
  image_object_path: "",
  image_content_hash: "",
  image_byte_size: 0,
  image_width_px: 0,
  image_height_px: 0,
  image_url: "",
});

const isEditingBuiltin = computed(() => editingItem.value?.source_kind === "builtin");

const formVectorSymbol = computed(() =>
  furnitureSvgNodes({
    categoryId: form.semantic_category,
    width: Math.max(100, form.width_mm || 100),
    depth: Math.max(10, form.depth_mm || 100),
    presetId: editingItem.value?.preset_id || `${form.semantic_category}-1`,
  }),
);

const selectedCategoryMeta = computed(() =>
  categories.value.find((item) => item.code === form.semantic_category) ?? null,
);

const canBind3d = computed(() => Boolean(selectedCategoryMeta.value?.supports_3d_binding));

const eligible3dAssets = computed(() => {
  const targetCategory = selectedCategoryMeta.value?.design_asset_category;
  if (!targetCategory) return [];
  const exact = active3dAssets.value.filter(
    (asset) => asset.semantic_category === targetCategory,
  );
  return exact.length > 0 ? exact : active3dAssets.value;
});

const calibrationBoxStyle = computed(() => {
  const maxW = 200;
  const maxH = 170;
  const w = Math.max(100, form.width_mm || 100);
  const d = Math.max(10, form.depth_mm || 100);
  const scale = Math.min(maxW / w, maxH / d);
  return {
    width: `${Math.max(52, Math.round(w * scale))}px`,
    height: `${Math.max(52, Math.round(d * scale))}px`,
  };
});

/** 墙饰只有几十毫米厚，俯视图比例推算不出可靠厚度，沿用当前尺寸。 */
const isWallCategory = computed(() => isWallMounted({ categoryId: form.semantic_category }));

function round50(value: number): number {
  return Math.max(100, Math.min(10000, Math.round(value / 50) * 50));
}

function openCreateDrawer() {
  editingItem.value = null;
  uploadedFileName.value = "";
  imageTrimmed.value = true;
  sizeSourceLabel.value = "";
  const firstCat = categories.value[0];
  form.name = "";
  form.semantic_category = firstCat?.code || "sofa";
  form.width_mm = firstCat?.default_width_mm || 2400;
  form.depth_mm = firstCat?.default_depth_mm || 950;
  form.height_mm = firstCat?.default_height_mm || 850;
  form.resize_mode = "proportional";
  form.design_asset_id = null;
  form.image_object_path = "";
  form.image_content_hash = "";
  form.image_byte_size = 0;
  form.image_width_px = 0;
  form.image_height_px = 0;
  form.image_url = "";
  drawerVisible.value = true;
}

function openEditDrawer(row: PlanFurnitureItemView) {
  editingItem.value = row;
  uploadedFileName.value = "";
  imageTrimmed.value = true;
  sizeSourceLabel.value = row.design_asset_id ? "3D 家具" : "";
  form.name = row.name;
  form.semantic_category = row.semantic_category;
  form.width_mm = row.width_mm;
  form.depth_mm = row.depth_mm;
  form.height_mm = row.height_mm;
  form.resize_mode = row.resize_mode;
  form.design_asset_id = row.design_asset_id ?? null;
  form.image_object_path = row.image_object_path ?? "";
  form.image_content_hash = row.image_content_hash ?? "";
  form.image_byte_size = row.image_byte_size ?? 0;
  form.image_width_px = row.image_width_px ?? 0;
  form.image_height_px = row.image_height_px ?? 0;
  form.image_url = row.image_url ?? "";
  drawerVisible.value = true;
}

function restoreBuiltinVector() {
  uploadedFileName.value = "";
  form.image_object_path = "";
  form.image_content_hash = "";
  form.image_byte_size = 0;
  form.image_width_px = 0;
  form.image_height_px = 0;
  form.image_url = "";
}

function onCategoryChange() {
  if (!canBind3d.value) {
    form.design_asset_id = null;
  }
  const meta = selectedCategoryMeta.value;
  if (!editingItem.value && meta && !form.design_asset_id && sizeSourceLabel.value !== "文件名识别") {
    form.height_mm = meta.default_height_mm;
    if (!isWallCategory.value && form.image_width_px > 0 && form.image_height_px > 0) {
      form.width_mm = meta.default_width_mm;
      form.depth_mm = round50(form.width_mm / (form.image_width_px / form.image_height_px));
      sizeSourceLabel.value = "按比例推算";
    } else {
      form.width_mm = meta.default_width_mm;
      form.depth_mm = meta.default_depth_mm;
    }
  }
}

function onLinked3dChange(assetId: string | null) {
  if (!assetId) return;
  const asset = active3dAssets.value.find((item) => item.id === assetId);
  const v = asset?.version;
  if (!v) return;
  if (v.width_mm && v.width_mm > 0) form.width_mm = Math.round(v.width_mm);
  if (v.depth_mm && v.depth_mm > 0) form.depth_mm = Math.round(v.depth_mm);
  if (v.height_mm && v.height_mm > 0) form.height_mm = Math.round(v.height_mm);
  sizeSourceLabel.value = "3D 家具";
}

async function onFileSelected(event: Event) {
  const input = event.target as HTMLInputElement;
  const file = input.files?.[0];
  if (!file) return;
  input.value = "";
  imageUploading.value = true;
  errorMessage.value = "";
  try {
    const res = await uploadPlanFurnitureImage(file);
    uploadedFileName.value = file.name;
    imageTrimmed.value = res.trimmed;
    form.image_object_path = res.image_object_path;
    form.image_content_hash = res.image_content_hash;
    form.image_byte_size = res.image_byte_size;
    form.image_width_px = res.image_width_px;
    form.image_height_px = res.image_height_px;
    form.image_url = res.image_url;

    if (!form.name.trim() && res.suggested_name) {
      form.name = res.suggested_name;
    }
    if (!form.design_asset_id) {
      if (res.detected_width_mm && res.detected_depth_mm) {
        form.width_mm = res.detected_width_mm;
        form.depth_mm = res.detected_depth_mm;
        if (res.detected_height_mm) form.height_mm = res.detected_height_mm;
        sizeSourceLabel.value = "文件名识别";
      } else if (!isWallCategory.value && res.aspect_ratio > 0) {
        const baseW = selectedCategoryMeta.value?.default_width_mm || form.width_mm || 1200;
        form.width_mm = baseW;
        form.depth_mm = round50(baseW / res.aspect_ratio);
        sizeSourceLabel.value = "按比例推算";
      }
    }
  } catch (error) {
    errorMessage.value = getErrorMessage(error, "图片上传失败");
  } finally {
    imageUploading.value = false;
  }
}

async function submitForm(publishImmediately: boolean) {
  if (!isEditingBuiltin.value && !form.image_object_path) {
    errorMessage.value = "请先上传 2D 透明俯视图";
    return;
  }
  if (!form.name.trim()) {
    errorMessage.value = "请填写家具名称";
    return;
  }
  submitting.value = true;
  errorMessage.value = "";
  successMessage.value = "";
  try {
    if (editingItem.value) {
      const hasImage = Boolean(form.image_object_path);
      await updatePlanFurnitureItem(editingItem.value.id, {
        name: form.name.trim(),
        ...(isEditingBuiltin.value ? {} : { semantic_category: form.semantic_category }),
        width_mm: form.width_mm,
        depth_mm: form.depth_mm,
        height_mm: form.height_mm,
        resize_mode: form.resize_mode,
        design_asset_id: canBind3d.value ? (form.design_asset_id || null) : null,
        ...(hasImage
          ? {
            image_object_path: form.image_object_path,
            image_content_hash: form.image_content_hash,
            image_byte_size: form.image_byte_size,
            image_width_px: form.image_width_px,
            image_height_px: form.image_height_px,
          }
          : isEditingBuiltin.value
            ? { image_object_path: null }
            : {}),
      });
      successMessage.value = `已更新「${form.name.trim()}」`;
    } else {
      await createPlanFurnitureItem({
        name: form.name.trim(),
        semantic_category: form.semantic_category,
        width_mm: form.width_mm,
        depth_mm: form.depth_mm,
        height_mm: form.height_mm,
        resize_mode: form.resize_mode,
        design_asset_id: canBind3d.value ? (form.design_asset_id || null) : null,
        image_object_path: form.image_object_path,
        image_content_hash: form.image_content_hash,
        image_byte_size: form.image_byte_size,
        image_width_px: form.image_width_px,
        image_height_px: form.image_height_px,
        publish: publishImmediately,
      });
      successMessage.value = publishImmediately
        ? `已发布「${form.name.trim()}」`
        : `已保存草稿「${form.name.trim()}」`;
    }
    drawerVisible.value = false;
    await loadAll();
  } catch (error) {
    errorMessage.value = getErrorMessage(error, "保存 2D 家具失败");
  } finally {
    submitting.value = false;
  }
}

async function handlePublish(row: PlanFurnitureItemView) {
  errorMessage.value = "";
  successMessage.value = "";
  try {
    await publishPlanFurnitureItem(row.id);
    successMessage.value = `已发布「${row.name}」`;
    await loadAll();
  } catch (error) {
    errorMessage.value = getErrorMessage(error, "发布失败");
  }
}

async function handleRetire(row: PlanFurnitureItemView) {
  try {
    await ElMessageBox.confirm(
      `确认下线「${row.name}」？下线后管理端与小程序目录将不再提供新增该家具。`,
      "下线确认",
      { confirmButtonText: "确认下线", cancelButtonText: "取消", type: "warning" },
    );
  } catch {
    return;
  }
  errorMessage.value = "";
  successMessage.value = "";
  try {
    await retirePlanFurnitureItem(row.id);
    successMessage.value = `已下线「${row.name}」`;
    await loadAll();
  } catch (error) {
    errorMessage.value = getErrorMessage(error, "下线失败");
  }
}

async function handleDelete(row: PlanFurnitureItemView) {
  try {
    await ElMessageBox.confirm(
      `确认删除「${row.name}」？删除后将从列表移除。`,
      "删除确认",
      { confirmButtonText: "确认删除", cancelButtonText: "取消", type: "warning" },
    );
  } catch {
    return;
  }
  errorMessage.value = "";
  successMessage.value = "";
  try {
    await deletePlanFurnitureItem(row.id);
    successMessage.value = `已删除「${row.name}」`;
    await loadAll();
  } catch (error) {
    errorMessage.value = getErrorMessage(error, "删除失败");
  }
}

async function loadAll() {
  loading.value = true;
  errorMessage.value = "";
  try {
    const [loadedItems, loadedCategories, loadedAssets] = await Promise.all([
      listPlanFurnitureItems(),
      listPlanFurnitureCategories(),
      listDesignAssets({ status: "active" }).catch(() => [] as DesignAsset[]),
    ]);
    items.value = loadedItems;
    categories.value = loadedCategories;
    active3dAssets.value = loadedAssets;
  } catch (error) {
    errorMessage.value = getErrorMessage(error, "加载 2D 家具库失败");
  } finally {
    loading.value = false;
  }
}

onMounted(() => {
  void loadAll();
});
</script>

<style scoped>
.create-button {
  margin-left: auto;
}

.furniture-cell {
  display: flex;
  align-items: center;
  gap: 10px;
}

.thumb-button {
  width: 44px;
  height: 44px;
  padding: 4px;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-button);
  background: var(--color-bg-page);
  display: flex;
  align-items: center;
  justify-content: center;
  cursor: pointer;
  flex-shrink: 0;
}

.thumb-button:hover {
  border-color: var(--color-primary);
}

.thumb-image,
.thumb-svg {
  max-width: 100%;
  max-height: 100%;
  object-fit: contain;
}

.name-row {
  display: flex;
  align-items: center;
  gap: 6px;
}

.furniture-meta,
.linked-asset {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
}

.name-button {
  padding: 0;
  border: 0;
  background: transparent;
  color: var(--color-text-heading);
  font-size: var(--font-size-body);
  font-weight: var(--font-weight-title);
  text-align: left;
  cursor: pointer;
}

.name-button:hover {
  color: var(--color-primary);
}

.linked-name {
  color: var(--color-text-primary);
  font-weight: 500;
}

.mono-text {
  font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
}

.mono-sub {
  color: var(--color-text-muted);
  font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
  font-size: var(--font-size-caption);
}

.muted {
  color: var(--color-text-secondary);
  font-size: var(--font-size-caption);
}

.size-cell {
  display: flex;
  align-items: center;
  gap: 8px;
}

.row-actions {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}

.drawer-grid {
  display: grid;
  grid-template-columns: 1.15fr 1fr;
  gap: 20px;
}

.drawer-form,
.drawer-preview {
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.form-block {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.block-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.block-title {
  color: var(--color-text-heading);
  font-size: var(--font-size-body);
  font-weight: var(--font-weight-title);
}

.two-col {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 10px;
}

.three-col {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 10px;
}

.dim-field {
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.dim-field :deep(.el-input-number) {
  width: 100%;
}

.dim-label {
  color: var(--color-text-secondary);
  font-size: var(--font-size-caption);
}

.segmented-control {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 6px;
  padding: 4px;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-button);
  background: var(--color-bg-page);
}

.segmented-btn {
  height: 32px;
  border: 0;
  border-radius: 6px;
  background: transparent;
  color: var(--color-text-secondary);
  font-size: var(--font-size-body);
  cursor: pointer;
}

.segmented-btn.active {
  background: var(--color-bg-base);
  color: var(--color-text-heading);
  font-weight: var(--font-weight-title);
  box-shadow: 0 1px 2px rgba(17, 24, 39, 0.08);
}

.asset-bind-box {
  padding: 12px;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-card);
  background: var(--color-bg-page);
}

.synced-hint {
  color: var(--color-success);
  font-size: var(--font-size-caption);
}

.upload-dropzone {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 6px;
  padding: 18px 12px;
  border: 1px dashed var(--color-border-strong);
  border-radius: var(--radius-card);
  background: var(--color-bg-page);
  cursor: pointer;
}

.upload-dropzone:hover {
  border-color: var(--color-primary);
}

.upload-dropzone.uploading {
  opacity: 0.7;
  cursor: wait;
}

.hidden-file-input {
  display: none;
}

.upload-cta {
  color: var(--color-primary);
  font-weight: 500;
}

.calibration-stage {
  position: relative;
  display: flex;
  align-items: center;
  justify-content: center;
  min-height: 220px;
  padding: 36px 24px 24px;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-card);
  background-color: var(--color-bg-base);
  background-image:
    linear-gradient(45deg, var(--color-bg-subtle) 25%, transparent 25%),
    linear-gradient(-45deg, var(--color-bg-subtle) 25%, transparent 25%),
    linear-gradient(45deg, transparent 75%, var(--color-bg-subtle) 75%),
    linear-gradient(-45deg, transparent 75%, var(--color-bg-subtle) 75%);
  background-size: 14px 14px;
  background-position: 0 0, 0 7px, 7px -7px, -7px 0;
  overflow: hidden;
}

.calibration-stage.large {
  min-height: 300px;
}

.wall-back-bar {
  position: absolute;
  top: 0;
  left: 0;
  right: 0;
  height: 26px;
  display: flex;
  align-items: center;
  justify-content: center;
  background: var(--color-primary-light);
  border-bottom: 1px dashed var(--color-primary);
  color: var(--color-primary);
  font-size: var(--font-size-caption);
  font-weight: 500;
}

.calibration-box {
  position: relative;
  border: 1px dashed var(--color-primary);
  display: flex;
  align-items: center;
  justify-content: center;
}

.calibration-image {
  width: 100%;
  height: 100%;
  object-fit: contain;
}

.calibration-image.free {
  object-fit: fill;
}

.calibration-svg {
  width: 100%;
  height: 100%;
  display: block;
}

.quick-preview-svg {
  width: 200px;
  height: 150px;
  display: block;
}

.dim-badge {
  position: absolute;
  padding: 1px 6px;
  border: 1px solid var(--color-border);
  border-radius: 4px;
  background: var(--color-bg-base);
  color: var(--color-text-primary);
  font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
  font-size: 11px;
  white-space: nowrap;
}

.dim-badge.bottom {
  bottom: -24px;
  left: 50%;
  transform: translateX(-50%);
}

.dim-badge.right {
  right: -62px;
  top: 50%;
  transform: translateY(-50%);
}

.pipeline-tags {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}

.quick-preview {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.quick-preview-image {
  max-width: 220px;
  max-height: 160px;
  object-fit: contain;
}

.quick-preview-meta {
  display: flex;
  flex-wrap: wrap;
  gap: 10px 16px;
  color: var(--color-text-secondary);
  font-size: var(--font-size-caption);
}

.drawer-footer {
  display: flex;
  align-items: center;
  justify-content: space-between;
}

.drawer-footer-actions {
  display: flex;
  align-items: center;
  gap: 8px;
}

.table-footer {
  gap: var(--spacing-card);
  flex-wrap: wrap;
}

.table-footer-actions {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: var(--spacing-card);
  min-width: 0;
}
</style>
