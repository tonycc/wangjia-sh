<template>
  <section class="ops-page design-asset-detail" v-loading="loading">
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
    <el-alert
      v-if="sourceUploadWarning"
      :title="sourceUploadWarning"
      type="warning"
      show-icon
      @close="sourceUploadWarning = ''"
    />

    <template v-if="asset">
      <section class="content-panel asset-summary">
        <div class="asset-summary-heading">
          <div>
            <p class="eyebrow">{{ asset.code }} · {{ asset.semantic_category }}</p>
            <h2>{{ asset.name }}</h2>
            <p class="muted">
              工作版本 {{ asset.working_content_version || "—" }} ·
              更新于 {{ formatDateTime(asset.updated_at) }}
            </p>
          </div>
          <div class="summary-actions">
            <span :class="['status-tag', assetStatusClass(asset.status)]">
              {{ assetStatusLabel(asset.status) }}
            </span>
            <span :class="['status-tag', derivationStatusClass(asset.derivation_status)]">
              {{ derivationStatusLabel(asset.derivation_status) }}
            </span>
            <el-button size="small" :loading="loading" @click="load">刷新</el-button>
          </div>
        </div>

        <div class="summary-grid">
          <div>
            <span class="label">源模型</span>
            <strong>{{ asset.source_ready ? "已入库" : "待上传" }}</strong>
          </div>
          <div>
            <span class="label">自动派生</span>
            <strong>{{ derivationStatusLabel(asset.derivation_status) }}</strong>
          </div>
          <div>
            <span class="label">质量审核</span>
            <strong>{{ qualityLabel(asset.quality_status) }}</strong>
          </div>
          <div>
            <span class="label">识别尺寸</span>
            <strong>{{ dimensionLabel }}</strong>
          </div>
          <div>
            <span class="label">物品类别</span>
            <strong>{{ categoryLabel }}</strong>
          </div>
          <div>
            <span class="label">适用空间</span>
            <div class="style-binding-row">
              <template v-if="roomLabels.length">
                <el-tag
                  v-for="label in roomLabels"
                  :key="label"
                  size="small"
                  effect="plain"
                  class="style-tag"
                >
                  {{ label }}
                </el-tag>
              </template>
              <span v-else class="muted">全部空间</span>
              <el-button
                v-if="canWrite && (asset.classification_editable || asset.room_scope_editable)"
                link
                type="primary"
                size="small"
                @click="openClassificationDialog"
              >
                编辑
              </el-button>
            </div>
          </div>
          <div>
            <span class="label">适用风格</span>
            <div class="style-binding-row">
              <template v-if="styleLabels.length">
                <el-tag
                  v-for="label in styleLabels"
                  :key="label"
                  size="small"
                  effect="plain"
                  class="style-tag"
                >
                  {{ label }}
                </el-tag>
              </template>
              <span v-else class="muted">通用 · 未绑定</span>
              <el-button
                v-if="canWrite"
                link
                type="primary"
                size="small"
                @click="openStyleDialog"
              >
                编辑
              </el-button>
            </div>
          </div>
        </div>

        <div v-if="derivationInProgress" class="derivation-progress">
          <div class="derivation-progress-head">
            <strong>
              自动派生进行中 · 当前阶段：{{ derivationProgressInfo?.label || "等待转换 Worker" }}
            </strong>
            <span class="auto-refresh-note">
              每 {{ Math.round(POLL_INTERVAL_MS / 1000) }} 秒自动刷新，完成后自动更新预览
            </span>
          </div>
          <div class="progress-steps">
            <template v-for="(label, index) in derivationStageLabels" :key="label">
              <span
                class="progress-step"
                :class="{
                  done: derivationProgressInfo && index < derivationProgressInfo.index,
                  current: derivationProgressInfo && index === derivationProgressInfo.index,
                }"
              >
                <span class="step-dot">
                  {{ derivationProgressInfo && index < derivationProgressInfo.index ? "✓" : index + 1 }}
                </span>
                {{ label }}
              </span>
              <span
                v-if="index < derivationStageLabels.length - 1"
                class="step-line"
                :class="{ done: derivationProgressInfo && index < derivationProgressInfo.index }"
              />
            </template>
          </div>
        </div>
      </section>

      <section v-if="asset.version && !asset.version.source" class="content-panel">
        <div class="section-heading">
          <div>
            <h3>上传源模型</h3>
            <p class="muted">源文件入库后自动生成审核所需的 3D、外观参考与 AI 辅助产物。</p>
          </div>
          <span class="status-tag closed">待上传</span>
        </div>
        <div class="source-empty">
          <el-empty description="当前版本尚未上传源模型" :image-size="80" />
          <div v-if="canWrite && asset.status === 'draft'" class="source-upload">
            <input
              :key="sourceInputKey"
              class="file-input"
              type="file"
              accept=".fbx,.obj,.zip,model/obj,text/plain,application/zip,application/octet-stream"
              :disabled="uploadingSource"
              @change="selectSourceFile"
            />
            <el-button
              type="primary"
              :loading="uploadingSource || sourceFileChecking"
              :disabled="!sourceFile || sourceFileChecking || !!sourceFileError"
              @click="uploadSource"
            >
              {{ sourceFileChecking ? "检查文件" : sourceUploadStage || "上传源模型" }}
            </el-button>
            <p v-if="sourceFileError" class="danger-note source-file-feedback" role="alert">
              {{ sourceFileError }}
            </p>
            <p v-if="sourceFileNotice" class="field-hint source-file-feedback">
              {{ sourceFileNotice }}
            </p>
            <p class="field-hint">
              支持 Binary FBX、OBJ，或仅含一个 FBX/OBJ、MTL 与本地贴图的 ZIP，最大 200 MiB。
              OBJ 没有单位元数据，系统会在米、厘米、毫米中自动推断，仍建议按真实尺寸导出。
            </p>
          </div>
        </div>
      </section>

      <div v-if="asset.version?.source" class="review-workspace">
        <section class="content-panel preview-panel">
          <div class="section-heading">
            <div>
              <h3>资产预览</h3>
              <p class="muted">缩略图快速定位视角，宫格模式可同时对比四个方向。</p>
            </div>
            <span class="muted">签名链接有效期 10 分钟</span>
          </div>

          <el-alert
            v-if="latestJob?.status === 'failed'"
            class="preview-alert"
            type="error"
            :closable="false"
            show-icon
          >
            <template #title>
              <strong v-if="latestJob.error_code">{{ latestJob.error_code }} · </strong>
              {{ latestJob.error_message || "自动派生失败，请查看技术信息后重试。" }}
              已失败 {{ latestJob.attempt_count }} / {{ latestJob.max_attempts }} 次。
            </template>
            <template #default>
              <el-button
                v-if="latestJob.retryable && canWrite && asset.status === 'draft'"
                size="small"
                type="primary"
                data-action="retry-derivation"
                :loading="retryingJobId === latestJob.id"
                @click="retryDerivation(latestJob)"
              >
                重新派生
              </el-button>
            </template>
          </el-alert>

          <div v-if="previewItems.length" class="preview-toolbar">
            <div class="view-mode-switch">
              <button
                type="button"
                :class="{ active: previewMode === 'single' }"
                data-mode="single"
                @click="previewMode = 'single'"
              >
                单视图
              </button>
              <button
                type="button"
                :class="{ active: previewMode === 'grid' }"
                data-mode="grid"
                :disabled="!gridPreviewItems.length"
                @click="previewMode = 'grid'"
              >
                四视图对比
              </button>
            </div>
            <span class="muted">{{ previewItems.length }} 个可预览产物</span>
          </div>

          <div v-if="previewItems.length" class="preview-thumbs" aria-label="选择预览产物">
            <button
              v-for="item in previewItems"
              :key="item.key"
              type="button"
              class="preview-thumb"
              :class="{ active: item.key === selectedPreviewKey && previewMode === 'single' }"
              :data-preview-purpose="item.artifact.purpose"
              @click="selectPreview(item.key)"
            >
              <span class="thumb-canvas">
                <span v-if="item.kind === 'model'" class="thumb-3d-badge">3D</span>
                <img
                  v-if="item.kind === 'image'"
                  class="thumb-image"
                  :src="item.artifact.preview_url || ''"
                  :alt="item.label"
                  loading="lazy"
                />
                <span v-else class="thumb-model-placeholder">GLB</span>
                <span
                  :class="['thumb-check', item.artifact.quality_status === 'passed' ? 'ok' : 'bad']"
                >
                  {{ item.artifact.quality_status === "passed" ? "✓" : "✕" }}
                </span>
              </span>
              <span class="thumb-label">
                <span>{{ item.label }}</span>
                <span>{{ formatByteSize(item.artifact.byte_size) }}</span>
              </span>
            </button>
          </div>

          <div v-show="previewMode === 'single'" class="preview-stage">
            <DesignAssetModelViewer
              v-if="selectedPreview?.kind === 'model' && selectedPreview.artifact.preview_url"
              :key="selectedPreview.artifact.preview_url"
              :src="selectedPreview.artifact.preview_url"
              :alt="`${asset.name} ${selectedPreview.label}`"
              @refresh="refreshPreview"
            />
            <el-image
              v-else-if="selectedPreview?.kind === 'image' && selectedPreview.artifact.preview_url"
              class="asset-image-preview"
              :src="selectedPreview.artifact.preview_url"
              :alt="`${asset.name} ${selectedPreview.label}`"
              fit="contain"
              preview-teleported
              @error="handlePreviewImageError"
            />
            <el-empty v-else :description="previewEmptyMessage" :image-size="96" />
          </div>

          <div v-if="previewMode === 'grid' && gridPreviewItems.length" class="preview-grid">
            <div
              v-for="item in gridPreviewItems"
              :key="item.key"
              class="preview-grid-cell"
            >
              <span class="cell-label">{{ item.label.replace("外观·", "") }}</span>
              <img
                class="grid-image"
                :src="item.artifact.preview_url || ''"
                :alt="`${asset.name} ${item.label}`"
                loading="lazy"
              />
            </div>
          </div>

          <el-alert
            v-if="previewError"
            :title="previewError"
            type="error"
            :closable="false"
            show-icon
          >
            <template #default>
              <el-button size="small" @click="refreshPreview">刷新预览链接</el-button>
            </template>
          </el-alert>

          <div v-if="selectedPreview && previewMode === 'single'" class="preview-caption">
            <div>
              <strong>{{ selectedPreview.label }}</strong>
              <span class="muted">{{ artifactMetricLabel(selectedPreview.artifact) }}</span>
            </div>
            <span
              :class="[
                'status-tag',
                selectedPreview.artifact.quality_status === 'passed' ? 'success' : 'failed',
              ]"
            >
              {{ qualityLabel(selectedPreview.artifact.quality_status) }}
            </span>
          </div>
        </section>

        <aside class="content-panel review-panel">
          <div class="section-heading">
            <div>
              <h3>质量审核</h3>
              <p class="muted">审核通过后将立即发布当前版本。</p>
            </div>
            <span :class="['status-tag', qualityStatusClass(asset.quality_status)]">
              {{ qualityLabel(asset.quality_status) }}
            </span>
          </div>

          <ul class="audit-checklist">
            <li>
              <div>
                <strong>模型解析</strong>
                <span>标准化主模型、尺寸与坐标信息</span>
              </div>
              <span :class="['status-tag', readinessTagClass(asset.catalog_ready)]">
                {{ readinessLabel(asset.catalog_ready) }}
              </span>
            </li>
            <li>
              <div>
                <strong>小程序交付</strong>
                <span>双 LOD 预览产物</span>
              </div>
              <span :class="['status-tag', readinessTagClass(asset.mobile_ready)]">
                {{ readinessLabel(asset.mobile_ready) }}
              </span>
            </li>
            <li>
              <div>
                <strong>3D 交互预览</strong>
                <span>检查比例、轮廓、朝向与明显破面</span>
              </div>
              <span :class="['status-tag', hasModelPreview ? 'success' : 'closed']">
                {{ hasModelPreview ? "可查看" : "缺失" }}
              </span>
            </li>
            <li>
              <div>
                <strong>外观参考图</strong>
                <span>检查材质、贴图与主要视角</span>
              </div>
              <span :class="['status-tag', hasAppearancePreview ? 'success' : 'closed']">
                {{ hasAppearancePreview ? "可查看" : "缺失" }}
              </span>
            </li>
            <li>
              <div>
                <strong>服务端自动检查</strong>
                <span>{{ artifactCount }} 个产物的大小与复杂度门禁</span>
              </div>
              <span :class="['status-tag', automaticValidationPassed ? 'success' : 'failed']">
                {{ automaticValidationPassed ? "已通过" : "未通过" }}
              </span>
            </li>
          </ul>

          <div v-if="reviewAvailable" class="review-actions">
            <el-button type="success" data-action="open-review-pass" @click="openReview('passed')">
              审核通过并发布
            </el-button>
            <el-button type="danger" plain data-action="open-review-fail" @click="openReview('failed')">
              标记不通过
            </el-button>
          </div>
          <el-alert
            v-else
            :title="reviewBlockReason"
            type="info"
            :closable="false"
            show-icon
          />
        </aside>
      </div>

      <section v-if="asset.version" class="content-panel technical-panel">
        <div class="section-heading">
          <div>
            <h3>技术信息</h3>
            <p class="muted">源文件、任务、产物指标和报告默认收起，需要排障时再展开。</p>
          </div>
        </div>

        <el-collapse v-model="technicalSections" class="technical-collapse">
          <el-collapse-item name="source">
            <template #title>
              <div class="collapse-title">
                <strong>源文件与标准化信息</strong>
                <span class="muted">{{ asset.version.source?.file_name || "未上传" }}</span>
              </div>
            </template>
            <div v-if="asset.version.source" class="source-details">
              <div>
                <span class="label">文件</span>
                <strong>
                  {{ asset.version.source.file_name }} ·
                  {{ asset.version.source.format.toUpperCase() }} ·
                  {{ formatByteSize(asset.version.source.byte_size) }}
                </strong>
              </div>
              <div>
                <span class="label">识别尺寸</span>
                <strong>{{ dimensionLabel }}</strong>
              </div>
              <div>
                <span class="label">标准坐标</span>
                <strong>
                  v{{ asset.version.canonical_frame_version || "—" }} ·
                  前方 {{ asset.version.canonical_forward_axis || "—" }}
                </strong>
              </div>
              <div class="wide-field">
                <span class="label">SHA-256</span>
                <code class="code-text evidence-path">{{ asset.version.source.content_hash }}</code>
              </div>
              <div class="wide-field">
                <span class="label">私有对象键</span>
                <code class="code-text evidence-path">{{ asset.version.source.object_path }}</code>
              </div>
            </div>
            <el-empty v-else description="当前版本尚未上传源模型" :image-size="72" />
          </el-collapse-item>

          <el-collapse-item name="jobs">
            <template #title>
              <div class="collapse-title">
                <strong>自动派生任务</strong>
                <span class="muted">{{ asset.version.derivation_jobs.length }} 条记录</span>
              </div>
            </template>
            <el-table
              v-if="asset.version.derivation_jobs.length"
              :data="pagedDerivationJobs"
              class="data-table"
              size="small"
            >
              <el-table-column label="状态" width="120">
                <template #default="{ row }">
                  <span :class="['status-tag', derivationStatusClass(row.status)]">
                    {{ derivationStatusLabel(row.status) }}
                  </span>
                </template>
              </el-table-column>
              <el-table-column label="当前阶段" min-width="150">
                <template #default="{ row }">{{ jobStageLabel(row.current_stage) }}</template>
              </el-table-column>
              <el-table-column label="尝试次数" width="100">
                <template #default="{ row }">{{ row.attempt_count }} / {{ row.max_attempts }}</template>
              </el-table-column>
              <el-table-column label="创建时间" width="170">
                <template #default="{ row }">{{ formatDateTime(row.created_at) }}</template>
              </el-table-column>
              <el-table-column label="结果" min-width="220">
                <template #default="{ row }">
                  <div v-if="row.error_message" class="stack-cell">
                    <code v-if="row.error_code" class="code-text">{{ row.error_code }}</code>
                    <span class="danger-note">{{ row.error_message }}</span>
                  </div>
                  <span v-else class="muted">{{ jobResultLabel(row.status) }}</span>
                </template>
              </el-table-column>
              <el-table-column v-if="canWrite" label="操作" width="100" fixed="right">
                <template #default="{ row }">
                  <el-button
                    v-if="row.retryable && asset.status === 'draft'"
                    link
                    type="primary"
                    size="small"
                    data-action="retry-derivation"
                    :loading="retryingJobId === row.id"
                    @click="retryDerivation(row)"
                  >
                    重新派生
                  </el-button>
                  <span v-else class="muted">—</span>
                </template>
              </el-table-column>
            </el-table>
            <div v-if="jobTotal > 0" class="detail-pagination">
              <el-pagination
                v-model:current-page="jobPage"
                v-model:page-size="jobPageSize"
                :page-sizes="[10, 20, 50, 100]"
                :total="jobTotal"
                background
                layout="total, sizes, prev, pager, next"
                size="small"
              />
            </div>
            <el-empty v-else description="上传源模型后会自动创建派生任务" :image-size="72" />
          </el-collapse-item>

          <el-collapse-item name="artifacts">
            <template #title>
              <div class="collapse-title">
                <strong>派生产物指标</strong>
                <span class="muted">{{ artifactCount }} 个产物</span>
              </div>
            </template>
            <el-table
              v-if="asset.version.artifacts.length"
              :data="pagedArtifacts"
              class="data-table"
              size="small"
            >
              <el-table-column type="expand" width="44">
                <template #default="{ row }">
                  <div class="artifact-expand">
                    <div>
                      <span class="label">内容哈希</span>
                      <code class="code-text evidence-path">{{ row.content_hash }}</code>
                    </div>
                    <div>
                      <span class="label">私有对象键</span>
                      <code class="code-text evidence-path">{{ row.object_path }}</code>
                    </div>
                  </div>
                </template>
              </el-table-column>
              <el-table-column label="用途" min-width="190">
                <template #default="{ row }">
                  <div class="stack-cell">
                    <strong>{{ artifactPurposeLabel(row.purpose) }}</strong>
                    <code class="code-text">{{ row.purpose }} · {{ row.variant }}</code>
                  </div>
                </template>
              </el-table-column>
              <el-table-column label="格式与大小" width="150">
                <template #default="{ row }">
                  {{ row.format.toUpperCase() }} · {{ formatByteSize(row.byte_size) }}
                </template>
              </el-table-column>
              <el-table-column label="关键指标" min-width="260">
                <template #default="{ row }">{{ artifactMetricLabel(row) }}</template>
              </el-table-column>
              <el-table-column label="检查" width="100">
                <template #default="{ row }">
                  <span :class="['status-tag', row.quality_status === 'passed' ? 'success' : 'failed']">
                    {{ qualityLabel(row.quality_status) }}
                  </span>
                </template>
              </el-table-column>
            </el-table>
            <div v-if="artifactTotal > 0" class="detail-pagination">
              <el-pagination
                v-model:current-page="artifactPage"
                v-model:page-size="artifactPageSize"
                :page-sizes="[10, 20, 50, 100]"
                :total="artifactTotal"
                background
                layout="total, sizes, prev, pager, next"
                size="small"
              />
            </div>
            <el-empty v-else description="尚未生成派生产物" :image-size="72" />
          </el-collapse-item>

          <el-collapse-item name="reports">
            <template #title>
              <div class="collapse-title">
                <strong>自动检查报告</strong>
                <span class="muted">{{ asset.version.validation_reports.length }} 份报告</span>
              </div>
            </template>
            <el-table
              v-if="asset.version.validation_reports.length"
              :data="pagedValidationReports"
              class="data-table"
              size="small"
            >
              <el-table-column label="报告" min-width="220">
                <template #default="{ row }">
                  <div class="stack-cell">
                    <strong>{{ row.report_key }}</strong>
                    <span class="muted">{{ row.scope }}</span>
                  </div>
                </template>
              </el-table-column>
              <el-table-column label="结果" width="100">
                <template #default="{ row }">
                  <span :class="['status-tag', row.status === 'passed' ? 'success' : 'failed']">
                    {{ row.status === "passed" ? "已通过" : "未通过" }}
                  </span>
                </template>
              </el-table-column>
              <el-table-column label="关键指标" min-width="300">
                <template #default="{ row }">
                  <div class="stack-cell">
                    <span>{{ validationMetricLabel(row.metrics) }}</span>
                    <span v-if="row.issues.length" class="danger-note">
                      {{ validationIssueLabel(row.issues) }}
                    </span>
                  </div>
                </template>
              </el-table-column>
              <el-table-column label="报告哈希" min-width="260">
                <template #default="{ row }">
                  <code class="code-text evidence-path">{{ row.report_hash }}</code>
                </template>
              </el-table-column>
            </el-table>
            <div v-if="reportTotal > 0" class="detail-pagination">
              <el-pagination
                v-model:current-page="reportPage"
                v-model:page-size="reportPageSize"
                :page-sizes="[10, 20, 50, 100]"
                :total="reportTotal"
                background
                layout="total, sizes, prev, pager, next"
                size="small"
              />
            </div>
            <el-empty v-else description="尚无自动检查报告" :image-size="72" />
          </el-collapse-item>
        </el-collapse>
      </section>
    </template>

    <el-dialog
      v-model="classificationDialogVisible"
      title="编辑物品类别与适用空间"
      width="520px"
      destroy-on-close
    >
      <el-alert
        v-if="classificationError"
        :title="classificationError"
        type="error"
        show-icon
        :closable="false"
        style="margin-bottom: 12px"
      />
      <el-alert
        :title="asset?.classification_editable
          ? '源模型入库并开始派生后，物品类别将锁定；适用空间可以继续调整。'
          : asset?.room_scope_editable
            ? '物品类别已锁定；适用空间可以继续调整，修改不会重新派生模型。'
            : '物品类别和适用空间已锁定；当前不可修改分类信息。'"
        type="info"
        show-icon
        :closable="false"
        style="margin-bottom: 12px"
      />
      <el-form label-position="top">
        <el-form-item label="物品类别" required>
          <el-select
            v-model="classificationCategory"
            data-field="classification-category"
            filterable
            placeholder="请选择物品类别"
            style="width: 100%"
            :disabled="!asset?.classification_editable || classificationSaving"
          >
            <el-option
              v-for="item in enabledCategories"
              :key="item.code"
              :label="item.label"
              :value="item.code"
            />
          </el-select>
        </el-form-item>
        <el-form-item label="适用空间">
          <el-select
            v-model="classificationRooms"
            data-field="classification-rooms"
            multiple
            collapse-tags
            collapse-tags-tooltip
            placeholder="不选择则适用于全部空间"
            style="width: 100%"
            :disabled="!asset?.room_scope_editable || classificationSaving"
          >
            <el-option
              v-for="item in roomTypes"
              :key="item.code"
              :label="item.label"
              :value="item.code"
            />
          </el-select>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="classificationDialogVisible = false">取消</el-button>
        <el-button
          type="primary"
          :loading="classificationSaving"
          :disabled="!classificationCategory"
          data-action="save-classification"
          @click="saveClassification"
        >
          保存
        </el-button>
      </template>
    </el-dialog>

    <el-dialog
      v-model="styleDialogVisible"
      title="编辑适用风格"
      width="480px"
      destroy-on-close
    >
      <el-alert
        v-if="styleError"
        :title="styleError"
        type="error"
        show-icon
        :closable="false"
        style="margin-bottom: 12px"
      />
      <p class="muted" style="margin: 0 0 12px">
        选择该资产适用的设计风格；不选择则视为通用资产，所有风格均可使用。绑定风格不匹配时不会进入候选，也不会重新派生模型。
      </p>
      <el-select
        v-model="styleSelection"
        multiple
        placeholder="选择设计风格"
        style="width: 100%"
      >
        <el-option
          v-for="template in styleTemplates"
          :key="template.id"
          :label="template.name"
          :value="template.id"
        />
      </el-select>
      <template #footer>
        <el-button @click="styleDialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="styleSaving" @click="saveStyleBindings">
          保存
        </el-button>
      </template>
    </el-dialog>

    <el-dialog
      v-model="reviewDialogVisible"
      :title="reviewDecision === 'passed' ? '审核通过并发布' : '标记质量不通过'"
      width="520px"
      destroy-on-close
    >
      <el-form label-position="top">
        <div class="review-summary">
          <span><strong>{{ previewItems.length }}</strong> 个可预览产物</span>
          <span v-if="selectedModelArtifact?.triangle_count != null">
            <strong>{{ selectedModelArtifact.triangle_count.toLocaleString() }}</strong> 三角面
          </span>
          <span v-if="maxTextureEdge">
            贴图最长边 <strong>{{ maxTextureEdge }}px</strong>
          </span>
          <span><strong>{{ artifactCount }}</strong> 个产物{{ automaticValidationPassed ? "全部通过" : "未全部通过" }}自动检查</span>
        </div>
        <el-form-item :label="reviewDecision === 'failed' ? '不通过原因' : '审核备注（可选）'">
          <el-input
            v-model="reviewNote"
            type="textarea"
            :rows="4"
            :placeholder="
              reviewDecision === 'failed'
                ? '请说明比例、网格、材质或贴图存在的问题'
                : '可记录本次人工检查的重点'
            "
          />
          <p v-if="reviewDecision === 'failed'" class="field-hint">不通过时必须填写原因。</p>
        </el-form-item>
        <el-checkbox v-model="reviewAcknowledged">
          我已查看当前可用的 3D 预览和外观参考图，并确认本次审核结论
        </el-checkbox>
      </el-form>
      <template #footer>
        <el-button @click="reviewDialogVisible = false">取消</el-button>
        <el-button
          :type="reviewDecision === 'passed' ? 'success' : 'danger'"
          :loading="reviewSubmitting"
          :disabled="reviewSubmitDisabled"
          data-action="submit-review"
          @click="submitReview"
        >
          {{ reviewDecision === "passed" ? "确认通过并发布" : "确认不通过" }}
        </el-button>
      </template>
    </el-dialog>
  </section>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from "vue";
import { useRoute, useRouter } from "vue-router";
import DesignAssetModelViewer from "../../components/design-assets/DesignAssetModelViewer.vue";
import {
  completeDesignAssetSourceUpload,
  createDesignAssetSourceUploadIntent,
  getDesignAsset,
  getDesignAssetSemanticCategories,
  getErrorMessage,
  listStyleTemplateOptions,
  retryDesignAssetDerivationJob,
  reviewDesignAsset,
  updateDesignAsset,
  uploadDesignAssetSourceFile,
  type DesignAsset,
  type DesignAssetArtifact,
  type DesignAssetDerivationJob,
  type DesignAssetRoomType,
  type DesignAssetSemanticCategory,
  type StyleTemplateOption,
  type UpdateDesignAssetRequest,
} from "../../api/client";
import { useIdentityStore } from "../../stores/identity";
import { useLocalPagination } from "../../composables/useLocalPagination";
import {
  preflightDesignAssetSourceFile,
  SourceFilePreflightError,
} from "./source-file-preflight";
import {
  artifactMetricLabel,
  artifactPreviewLabel,
  artifactPurposeLabel,
  assetStatusClass,
  assetStatusLabel,
  createSourceUploadIdempotencyKey,
  derivationProgress,
  derivationStatusClass,
  derivationStatusLabel,
  formatByteSize,
  formatDateTime,
  formatMillimeters,
  jobResultLabel,
  jobStageLabel,
  qualityLabel,
  qualityStatusClass,
  sourceMimeType,
} from "./labels";

interface PreviewItem {
  key: string;
  label: string;
  kind: "model" | "image";
  artifact: DesignAssetArtifact;
}

const POLL_INTERVAL_MS = 8000;
const derivationStageLabels = ["检查源文件", "标准化", "生成产物", "自动检查"];
const inProgressStatuses = [
  "queued",
  "inspecting",
  "normalizing",
  "deriving",
  "validating",
  "processing",
];

const route = useRoute();
const router = useRouter();
const identity = useIdentityStore();
const asset = ref<DesignAsset | null>(null);
const loading = ref(false);
const uploadingSource = ref(false);
const sourceFileChecking = ref(false);
const retryingJobId = ref("");
const errorMessage = ref("");
const successMessage = ref("");
const sourceUploadWarning = ref("");
const sourceUploadStage = ref("");
const sourceFile = ref<File | null>(null);
const sourceFileError = ref("");
const sourceFileNotice = ref("");
const sourceInputKey = ref(0);
const technicalSections = ref<string[]>([]);
const selectedPreviewKey = ref("");
const previewMode = ref<"single" | "grid">("single");
const previewError = ref("");
const reviewDialogVisible = ref(false);
const reviewDecision = ref<"passed" | "failed">("passed");
const reviewNote = ref("");
const reviewAcknowledged = ref(false);
const reviewSubmitting = ref(false);
const styleTemplates = ref<StyleTemplateOption[]>([]);
const styleDialogVisible = ref(false);
const styleSelection = ref<string[]>([]);
const styleSaving = ref(false);
const styleError = ref("");
const semanticCategories = ref<DesignAssetSemanticCategory[]>([]);
const roomTypes = ref<DesignAssetRoomType[]>([]);
const classificationDialogVisible = ref(false);
const classificationCategory = ref("");
const classificationRooms = ref<string[]>([]);
const classificationSaving = ref(false);
const classificationError = ref("");
let sourceFileCheckSequence = 0;
let pollTimer: ReturnType<typeof setTimeout> | null = null;
let disposed = false;

const canWrite = computed(() => identity.hasPermission("design_asset:write"));
const canReview = computed(() => identity.hasPermission("design_asset:review"));
const enabledCategories = computed(() =>
  semanticCategories.value.filter((item) => item.enabled),
);
const derivationJobs = computed(() => asset.value?.version?.derivation_jobs || []);
const artifacts = computed(() => asset.value?.version?.artifacts || []);
const validationReports = computed(() => asset.value?.version?.validation_reports || []);
const latestJob = computed(() => asset.value?.version?.derivation_jobs[0] || null);
const artifactCount = computed(() => artifacts.value.length);
const {
  currentPage: jobPage,
  pageSize: jobPageSize,
  total: jobTotal,
  pagedItems: pagedDerivationJobs,
} = useLocalPagination(derivationJobs);
const {
  currentPage: artifactPage,
  pageSize: artifactPageSize,
  total: artifactTotal,
  pagedItems: pagedArtifacts,
} = useLocalPagination(artifacts);
const {
  currentPage: reportPage,
  pageSize: reportPageSize,
  total: reportTotal,
  pagedItems: pagedValidationReports,
} = useLocalPagination(validationReports);

const previewItems = computed<PreviewItem[]>(() => {
  const purposeOrder: Record<string, number> = {
    preview_lod1: 0,
    preview_lod2: 1,
    appearance_ref: 2,
  };
  const variantOrder: Record<string, number> = {
    iso: 0,
    front: 1,
    right: 2,
    back: 3,
    default: 4,
  };
  return artifacts.value
    .filter((item) =>
      item.preview_url
      && ["preview_lod1", "preview_lod2", "appearance_ref"].includes(item.purpose)
      && ["glb", "png", "webp"].includes(item.format)
    )
    .sort((left, right) => {
      const purposeDifference = (purposeOrder[left.purpose] ?? 99)
        - (purposeOrder[right.purpose] ?? 99);
      if (purposeDifference) return purposeDifference;
      return (variantOrder[left.variant] ?? 99) - (variantOrder[right.variant] ?? 99);
    })
    .map((artifact) => ({
      key: `${artifact.purpose}:${artifact.variant}`,
      label: artifactPreviewLabel(artifact),
      kind: artifact.format === "glb" ? "model" : "image",
      artifact,
    }));
});

const gridPreviewItems = computed(() => {
  const variantOrder: Record<string, number> = { iso: 0, front: 1, right: 2, back: 3 };
  return previewItems.value
    .filter((item) => item.artifact.purpose === "appearance_ref")
    .sort((left, right) =>
      (variantOrder[left.artifact.variant] ?? 99) - (variantOrder[right.artifact.variant] ?? 99)
    );
});

const selectedPreview = computed(
  () => previewItems.value.find((item) => item.key === selectedPreviewKey.value) || null,
);
const selectedModelArtifact = computed(
  () => previewItems.value.find((item) => item.kind === "model")?.artifact || null,
);
const maxTextureEdge = computed(() => {
  const edges = artifacts.value
    .map((item) => item.max_texture_edge_px)
    .filter((value): value is number => value != null);
  return edges.length ? Math.max(...edges) : null;
});
const hasModelPreview = computed(() =>
  previewItems.value.some(
    (item) => item.kind === "model"
      && ["preview_lod1", "preview_lod2"].includes(item.artifact.purpose),
  ),
);
const hasAppearancePreview = computed(() =>
  previewItems.value.some((item) => item.artifact.purpose === "appearance_ref"),
);
const automaticValidationPassed = computed(
  () => artifacts.value.length > 0
    && artifacts.value.every((item) => item.quality_status === "passed"),
);
const dimensionLabel = computed(() => {
  const version = asset.value?.version;
  if (!version?.width_mm || !version.depth_mm || !version.height_mm) return "待识别";
  return `${formatMillimeters(version.width_mm)} × ${formatMillimeters(version.depth_mm)} × ${formatMillimeters(version.height_mm)} mm`;
});
const categoryLabel = computed(() =>
  semanticCategories.value.find((item) => item.code === asset.value?.semantic_category)?.label
    ?? asset.value?.semantic_category
    ?? "—",
);
const roomTypeMap = computed(
  () => new Map(roomTypes.value.map((item) => [item.code, item.label])),
);
const roomLabels = computed(() =>
  (asset.value?.applicable_room_type_codes ?? []).map(
    (code) => roomTypeMap.value.get(code) ?? code,
  ),
);
const previewEmptyMessage = computed(() => {
  if (asset.value?.derivation_status === "failed") return "自动派生失败，暂时没有可审核的预览";
  if (inProgressStatuses.includes(asset.value?.derivation_status || "")) {
    return "模型正在转换，完成后会自动显示预览";
  }
  return "当前版本没有可访问的预览产物";
});
const derivationInProgress = computed(
  () => inProgressStatuses.includes(asset.value?.derivation_status || ""),
);
const derivationProgressInfo = computed(
  () => derivationProgress(asset.value?.derivation_status || ""),
);
const reviewAvailable = computed(
  () => Boolean(
    asset.value?.status === "draft"
      && canReview.value
      && asset.value.catalog_ready
      && asset.value.mobile_ready
      && hasModelPreview.value,
  ),
);
const reviewBlockReason = computed(() => {
  if (asset.value?.status !== "draft") return "当前版本已经结束草稿审核。";
  if (!canReview.value) return "当前账号没有 3D 家具审核权限。";
  if (!asset.value?.catalog_ready) return "等待标准化主模型、尺寸与坐标信息完成自动检查。";
  if (!asset.value?.mobile_ready) return "等待小程序双 LOD 产物完成自动检查。";
  if (!hasModelPreview.value) return "预览链接不可用，请刷新页面后重试。";
  return "当前状态暂不可审核。";
});
const reviewSubmitDisabled = computed(
  () => !reviewAcknowledged.value
    || (reviewDecision.value === "failed" && !reviewNote.value.trim()),
);

watch(
  previewItems,
  (items) => {
    if (!items.some((item) => item.key === selectedPreviewKey.value)) {
      selectedPreviewKey.value = items[0]?.key || "";
    }
  },
  { immediate: true },
);

watch(gridPreviewItems, (items) => {
  if (!items.length && previewMode.value === "grid") previewMode.value = "single";
});

function readinessLabel(ready: boolean) {
  if (ready) return "就绪";
  if (asset.value?.derivation_status === "failed") return "派生失败";
  if (derivationInProgress.value) return "派生中";
  return "待派生";
}

function readinessTagClass(ready: boolean) {
  if (ready) return "success";
  if (asset.value?.derivation_status === "failed") return "failed";
  if (derivationInProgress.value) return "processing";
  return "closed";
}

function validationMetricLabel(metrics: Record<string, unknown>) {
  const labels: Array<[string, string]> = [
    ["attempt_count", "失败尝试"],
    ["byte_size", "字节"],
    ["triangle_count", "三角面"],
    ["draw_call_count", "Draw Call"],
    ["max_texture_edge_px", "贴图最长边"],
    ["max_image_edge_px", "图片最长边"],
  ];
  const values = labels
    .filter(([key]) => metrics[key] !== null && metrics[key] !== undefined)
    .map(([key, label]) => `${label} ${String(metrics[key])}`);
  return values.join(" · ") || "无异常";
}

function validationIssueLabel(issues: unknown[]) {
  return issues
    .map((issue) => {
      if (!issue || typeof issue !== "object") return String(issue);
      const item = issue as Record<string, unknown>;
      const code = typeof item.code === "string" ? item.code : "VALIDATION_FAILED";
      const message = typeof item.message === "string" ? item.message : "自动检查未通过";
      return `${code}：${message}`;
    })
    .join("；");
}

function selectPreview(key: string) {
  selectedPreviewKey.value = key;
  previewMode.value = "single";
  previewError.value = "";
}

function handlePreviewImageError() {
  previewError.value = "图片预览链接可能已过期，请刷新预览链接后重试。";
}

async function refreshPreview() {
  previewError.value = "";
  await load();
}

async function selectSourceFile(event: Event) {
  const file = (event.target as HTMLInputElement).files?.[0] || null;
  const sequence = ++sourceFileCheckSequence;
  sourceFile.value = file;
  errorMessage.value = "";
  sourceFileError.value = "";
  sourceFileNotice.value = "";
  if (!file) return;

  sourceFileChecking.value = true;
  try {
    const result = await preflightDesignAssetSourceFile(file);
    if (sequence !== sourceFileCheckSequence) return;
    if (result.ignoredArchiveMetadataCount > 0) {
      sourceFileNotice.value = `文件预检通过；已识别并会忽略 ${result.ignoredArchiveMetadataCount} 个 macOS 隐藏文件。`;
    }
  } catch (error) {
    if (sequence !== sourceFileCheckSequence) return;
    sourceFileError.value = getErrorMessage(error, "源模型文件预检失败，请重新选择文件");
  } finally {
    if (sequence === sourceFileCheckSequence) sourceFileChecking.value = false;
  }
}

function stopPolling() {
  if (pollTimer) {
    clearTimeout(pollTimer);
    pollTimer = null;
  }
}

function schedulePolling() {
  stopPolling();
  if (!derivationInProgress.value) return;
  pollTimer = setTimeout(async () => {
    const hadModelPreview = hasModelPreview.value;
    await load();
    // 组件已卸载（onBeforeUnmount）后不再继续调度或修改状态
    if (disposed) return;
    if (!derivationInProgress.value) {
      successMessage.value = asset.value?.derivation_status === "failed"
        ? "自动派生失败，请查看错误信息后重试。"
        : "自动派生已完成，预览已更新。";
      if (hadModelPreview) previewError.value = "";
    } else {
      schedulePolling();
    }
  }, POLL_INTERVAL_MS);
}

async function load() {
  loading.value = true;
  try {
    asset.value = await getDesignAsset(String(route.params.id));
    errorMessage.value = "";
  } catch (error) {
    errorMessage.value = getErrorMessage(error, "资产加载失败");
  } finally {
    loading.value = false;
  }
}

const styleTemplateMap = computed(
  () => new Map(styleTemplates.value.map((t) => [t.id, t.name])),
);
const styleLabels = computed(() =>
  (asset.value?.style_template_ids ?? []).map(
    (id) => styleTemplateMap.value.get(id) ?? id,
  ),
);

function openStyleDialog() {
  styleSelection.value = [...(asset.value?.style_template_ids ?? [])];
  styleError.value = "";
  styleDialogVisible.value = true;
}

function openClassificationDialog() {
  if (!asset.value?.classification_editable && !asset.value?.room_scope_editable) return;
  classificationCategory.value = asset.value.semantic_category;
  classificationRooms.value = [...asset.value.applicable_room_type_codes];
  classificationError.value = "";
  classificationDialogVisible.value = true;
}

async function saveClassification() {
  if (!asset.value || !classificationCategory.value) return;
  classificationSaving.value = true;
  classificationError.value = "";
  const canEditClassification = asset.value.classification_editable;
  try {
    const body: UpdateDesignAssetRequest = {};
    if (asset.value.classification_editable) {
      body.semantic_category = classificationCategory.value;
    }
    if (asset.value.room_scope_editable) {
      body.applicable_room_type_codes = [...classificationRooms.value];
    }
    asset.value = await updateDesignAsset(asset.value.id, body);
    classificationDialogVisible.value = false;
    successMessage.value = canEditClassification
      ? "物品类别和适用空间已保存。"
      : "适用空间已保存。";
  } catch (error) {
    classificationError.value = getErrorMessage(error, "保存物品类别与适用空间失败");
  } finally {
    classificationSaving.value = false;
  }
}

async function saveStyleBindings() {
  if (!asset.value) return;
  styleSaving.value = true;
  styleError.value = "";
  try {
    await updateDesignAsset(asset.value.id, {
      style_template_ids: styleSelection.value,
    });
    styleDialogVisible.value = false;
    await load();
  } catch (error) {
    styleError.value = getErrorMessage(error, "保存适用风格失败");
  } finally {
    styleSaving.value = false;
  }
}

async function uploadSource() {
  const file = sourceFile.value;
  if (!file || !asset.value?.version) return;
  uploadingSource.value = true;
  try {
    sourceUploadStage.value = "检查文件";
    const preflightResult = await preflightDesignAssetSourceFile(file);
    sourceFileError.value = "";
    sourceFileNotice.value = preflightResult.ignoredArchiveMetadataCount > 0
      ? `文件预检通过；已识别并会忽略 ${preflightResult.ignoredArchiveMetadataCount} 个 macOS 隐藏文件。`
      : "";
    sourceUploadStage.value = "申请直传";
    const intent = await createDesignAssetSourceUploadIntent(
      asset.value.id,
      asset.value.version.id,
      {
        file_name: file.name,
        mime_type: sourceMimeType(file),
        byte_size: file.size,
        idempotency_key: createSourceUploadIdempotencyKey(),
      },
    );
    sourceUploadStage.value = "上传中";
    await uploadDesignAssetSourceFile(intent, file);
    sourceUploadStage.value = "校验入库";
    asset.value = await completeDesignAssetSourceUpload(
      asset.value.id,
      asset.value.version.id,
      intent.id,
    );
    sourceFile.value = null;
    sourceFileCheckSequence += 1;
    sourceInputKey.value += 1;
    sourceFileError.value = "";
    sourceFileNotice.value = "";
    sourceUploadWarning.value = "";
    errorMessage.value = "";
    await router.replace({ path: route.path });
    schedulePolling();
  } catch (error) {
    if (error instanceof SourceFilePreflightError) {
      sourceFileError.value = error.message;
    } else {
      errorMessage.value = getErrorMessage(error, "源模型上传失败，请检查文件后重试");
    }
  } finally {
    uploadingSource.value = false;
    sourceUploadStage.value = "";
  }
}

async function retryDerivation(job: DesignAssetDerivationJob) {
  if (!asset.value?.version || !canWrite.value || !job.retryable) return;
  retryingJobId.value = job.id;
  try {
    await retryDesignAssetDerivationJob(asset.value.id, asset.value.version.id, job.id);
    await load();
    successMessage.value = "失败任务已重新排队，转换 Worker 将继续处理。";
    errorMessage.value = "";
    schedulePolling();
  } catch (error) {
    errorMessage.value = getErrorMessage(error, "模型派生重试失败，请检查任务状态后重试");
  } finally {
    retryingJobId.value = "";
  }
}

function openReview(decision: "passed" | "failed") {
  if (!reviewAvailable.value) return;
  reviewDecision.value = decision;
  reviewNote.value = "";
  reviewAcknowledged.value = false;
  reviewDialogVisible.value = true;
}

async function submitReview() {
  if (!asset.value?.version || reviewSubmitDisabled.value) return;
  reviewSubmitting.value = true;
  try {
    asset.value = await reviewDesignAsset(asset.value.id, asset.value.version.id, {
      decision: reviewDecision.value,
      note: reviewNote.value.trim() || undefined,
    });
    successMessage.value = reviewDecision.value === "passed"
      ? "质量审核已通过，当前版本已发布。"
      : "已记录质量不通过结论。";
    errorMessage.value = "";
    reviewDialogVisible.value = false;
  } catch (error) {
    errorMessage.value = getErrorMessage(error, "审核提交失败");
  } finally {
    reviewSubmitting.value = false;
  }
}

onMounted(() => {
  if (route.query.sourceUpload === "failed") {
    const queryReason = Array.isArray(route.query.sourceUploadReason)
      ? route.query.sourceUploadReason[0]
      : route.query.sourceUploadReason;
    sourceUploadWarning.value = typeof queryReason === "string" && queryReason.trim()
      ? `资产草稿已创建，但源模型未入库：${queryReason.trim()}。请在本页重新选择文件上传。`
      : "资产草稿已创建，但源模型上传未完成，请在本页重新选择文件上传。";
  }
  void load().then(schedulePolling);
  void listStyleTemplateOptions()
    .then((list) => {
      styleTemplates.value = list;
    })
    .catch(() => {
      styleTemplates.value = [];
    });
  void getDesignAssetSemanticCategories()
    .then((catalog) => {
      semanticCategories.value = catalog.categories;
      roomTypes.value = catalog.room_types ?? [];
    })
    .catch(() => {
      semanticCategories.value = [];
      roomTypes.value = [];
    });
});

onBeforeUnmount(() => {
  disposed = true;
  stopPolling();
});
</script>

<style scoped>
.design-asset-detail {
  color: var(--color-text-primary);
}

.asset-summary,
.preview-panel,
.review-panel,
.technical-panel {
  min-width: 0;
}

.detail-pagination {
  display: flex;
  justify-content: flex-end;
  margin-top: var(--spacing-card);
}

.asset-summary-heading,
.section-heading,
.summary-actions,
.preview-caption {
  display: flex;
  align-items: center;
}

.asset-summary-heading,
.section-heading,
.preview-caption {
  justify-content: space-between;
}

.asset-summary-heading {
  align-items: flex-start;
  gap: var(--spacing-card);
}

.asset-summary-heading h2,
.section-heading h3,
.section-heading p,
.eyebrow {
  margin: 0;
}

.asset-summary-heading h2 {
  margin-top: calc(var(--spacing-card) / 4);
  color: var(--color-text-heading);
  font-size: var(--font-size-heading);
}

.eyebrow {
  color: var(--color-text-secondary);
  font-size: var(--font-size-caption);
}

.summary-actions {
  gap: calc(var(--spacing-card) / 2);
  flex-wrap: wrap;
}

.summary-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(180px, 1fr));
  gap: var(--spacing-card);
  margin-top: var(--spacing-card);
  padding-top: var(--spacing-card);
  border-top: 1px solid var(--color-border);
}

.style-binding-row {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
}

.style-tag {
  margin: 0;
}

.summary-grid > div,
.source-details > div,
.artifact-expand > div {
  display: grid;
  gap: calc(var(--spacing-card) / 4);
  min-width: 0;
}

.label {
  color: var(--color-text-secondary);
  font-size: var(--font-size-caption);
}

.section-heading {
  gap: var(--spacing-card);
  margin-bottom: var(--spacing-card);
}

.section-heading > div {
  display: grid;
  gap: calc(var(--spacing-card) / 4);
}

/* 派生进度条 */
.derivation-progress {
  margin-top: var(--spacing-card);
  padding: var(--spacing-card);
  border: 1px solid var(--color-primary-border, #BFDBFE);
  border-radius: var(--radius-card);
  background: var(--color-primary-light);
}

.derivation-progress-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--spacing-card);
  margin-bottom: calc(var(--spacing-card) / 2);
  color: var(--color-primary);
}

.auto-refresh-note {
  color: var(--color-text-secondary);
  font-size: var(--font-size-caption);
  font-weight: var(--font-weight-body);
}

.progress-steps {
  display: flex;
  align-items: center;
}

.progress-step {
  display: flex;
  align-items: center;
  gap: 8px;
  color: var(--color-text-muted);
  font-size: var(--font-size-caption);
  white-space: nowrap;
}

.progress-step .step-dot {
  display: flex;
  align-items: center;
  justify-content: center;
  width: 20px;
  height: 20px;
  flex-shrink: 0;
  border: 1px solid var(--color-border-strong);
  border-radius: 50%;
  background: var(--color-bg-base);
  font-size: var(--font-size-badge);
}

.progress-step.done {
  color: var(--color-success);
}

.progress-step.done .step-dot {
  border-color: var(--color-success);
  background: var(--color-success);
  color: var(--color-bg-base);
}

.progress-step.current {
  color: var(--color-primary);
  font-weight: var(--font-weight-title);
}

.progress-step.current .step-dot {
  border-color: var(--color-primary);
  color: var(--color-primary);
}

.step-line {
  flex: 1;
  min-width: 24px;
  height: 1px;
  margin: 0 10px;
  background: var(--color-border-strong);
}

.step-line.done {
  background: var(--color-success);
}

.review-workspace {
  display: grid;
  grid-template-columns: minmax(0, 2fr) minmax(320px, 0.85fr);
  align-items: start;
  gap: var(--spacing-section);
}

.preview-alert,
.preview-toolbar,
.preview-thumbs,
.preview-stage,
.preview-grid,
.preview-caption {
  margin-bottom: var(--spacing-card);
}

/* 视图切换 */
.preview-toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--spacing-card);
}

.view-mode-switch {
  display: inline-flex;
  padding: 2px;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-button);
  background: var(--color-bg-page);
}

.view-mode-switch button {
  height: 26px;
  padding: 0 12px;
  border: 0;
  border-radius: calc(var(--radius-button) - 2px);
  background: transparent;
  color: var(--color-text-secondary);
  font-size: var(--font-size-caption);
  cursor: pointer;
}

.view-mode-switch button.active {
  background: var(--color-bg-base);
  color: var(--color-primary);
  font-weight: var(--font-weight-title);
  box-shadow: 0 1px 2px rgba(17, 24, 39, 0.08);
}

.view-mode-switch button:disabled {
  cursor: default;
  opacity: 0.5;
}

/* 缩略图选择器 */
.preview-thumbs {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(108px, 1fr));
  gap: 10px;
}

.preview-thumb {
  position: relative;
  display: grid;
  gap: 6px;
  padding: 6px;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-button);
  background: var(--color-bg-base);
  cursor: pointer;
  text-align: left;
}

.preview-thumb.active {
  border-color: var(--color-primary);
  box-shadow: 0 0 0 1px var(--color-primary);
}

.thumb-canvas {
  position: relative;
  display: flex;
  align-items: center;
  justify-content: center;
  aspect-ratio: 4 / 3;
  overflow: hidden;
  border-radius: calc(var(--radius-button) - 2px);
  background-color: var(--color-bg-base);
  background-image:
    linear-gradient(45deg, var(--color-bg-subtle) 25%, transparent 25%),
    linear-gradient(-45deg, var(--color-bg-subtle) 25%, transparent 25%),
    linear-gradient(45deg, transparent 75%, var(--color-bg-subtle) 75%),
    linear-gradient(-45deg, transparent 75%, var(--color-bg-subtle) 75%);
  background-position: 0 0, 0 6px, 6px -6px, -6px 0;
  background-size: 12px 12px;
}

.thumb-image {
  width: 100%;
  height: 100%;
  object-fit: contain;
}

.thumb-model-placeholder {
  color: var(--color-text-muted);
  font-size: var(--font-size-caption);
  font-weight: var(--font-weight-title);
  letter-spacing: 1px;
}

.thumb-3d-badge {
  position: absolute;
  z-index: 1;
  left: 4px;
  top: 4px;
  padding: 1px 6px;
  border-radius: 4px;
  background: rgba(17, 24, 39, 0.72);
  color: var(--color-bg-base);
  font-size: 10px;
}

.thumb-check {
  position: absolute;
  z-index: 1;
  top: 4px;
  right: 4px;
  display: flex;
  align-items: center;
  justify-content: center;
  width: 16px;
  height: 16px;
  border-radius: 50%;
  color: var(--color-bg-base);
  font-size: 10px;
}

.thumb-check.ok {
  background: var(--color-success);
}

.thumb-check.bad {
  background: var(--color-danger);
}

.thumb-label {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 4px;
  color: var(--color-text-secondary);
  font-size: var(--font-size-badge);
}

.preview-thumb.active .thumb-label {
  color: var(--color-primary);
}

/* 预览舞台 */
.preview-stage {
  display: grid;
  min-height: 460px;
}

.preview-stage .el-empty,
.preview-stage :deep(.el-empty) {
  min-height: 460px;
  background: var(--color-bg-page);
  border: 1px dashed var(--color-border-strong);
  border-radius: var(--radius-card);
}

.asset-image-preview {
  width: 100%;
  height: 460px;
  background-color: var(--color-bg-base);
  background-image:
    linear-gradient(45deg, var(--color-bg-subtle) 25%, transparent 25%),
    linear-gradient(-45deg, var(--color-bg-subtle) 25%, transparent 25%),
    linear-gradient(45deg, transparent 75%, var(--color-bg-subtle) 75%),
    linear-gradient(-45deg, transparent 75%, var(--color-bg-subtle) 75%);
  background-position: 0 0, 0 12px, 12px -12px, -12px 0;
  background-size: 24px 24px;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-card);
}

/* 四视图宫格 */
.preview-grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 10px;
  min-height: 460px;
}

.preview-grid-cell {
  position: relative;
  display: flex;
  align-items: center;
  justify-content: center;
  overflow: hidden;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-card);
  background-color: var(--color-bg-base);
  background-image:
    linear-gradient(45deg, var(--color-bg-subtle) 25%, transparent 25%),
    linear-gradient(-45deg, var(--color-bg-subtle) 25%, transparent 25%),
    linear-gradient(45deg, transparent 75%, var(--color-bg-subtle) 75%),
    linear-gradient(-45deg, transparent 75%, var(--color-bg-subtle) 75%);
  background-position: 0 0, 0 8px, 8px -8px, -8px 0;
  background-size: 16px 16px;
}

.preview-grid-cell .cell-label {
  position: absolute;
  z-index: 1;
  left: 10px;
  top: 8px;
  padding: 1px 8px;
  border-radius: var(--radius-tag);
  background: rgba(255, 255, 255, 0.85);
  color: var(--color-text-secondary);
  font-size: var(--font-size-caption);
  font-weight: var(--font-weight-title);
}

.grid-image {
  width: 100%;
  height: 100%;
  object-fit: contain;
}

.preview-caption > div {
  display: grid;
  gap: calc(var(--spacing-card) / 4);
}

/* 审核面板 */
.review-panel {
  position: sticky;
  top: var(--spacing-card);
}

.audit-checklist {
  display: grid;
  gap: 0;
  margin: 0 0 var(--spacing-card);
  padding: 0;
  list-style: none;
  border-top: 1px solid var(--color-border);
}

.audit-checklist li {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--spacing-card);
  padding: var(--spacing-card) 0;
  border-bottom: 1px solid var(--color-border);
}

.audit-checklist li > div {
  display: grid;
  gap: calc(var(--spacing-card) / 4);
}

.audit-checklist li span:not(.status-tag) {
  color: var(--color-text-secondary);
  font-size: var(--font-size-caption);
  line-height: 1.5;
}

.review-actions {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: calc(var(--spacing-card) / 2);
}

.review-actions :deep(.el-button) {
  margin-left: 0;
}

.review-summary {
  display: flex;
  flex-wrap: wrap;
  gap: calc(var(--spacing-card) / 2) var(--spacing-card);
  margin-bottom: var(--spacing-card);
  padding: 10px 12px;
  border-radius: var(--radius-button);
  background: var(--color-bg-page);
  color: var(--color-text-secondary);
  font-size: var(--font-size-caption);
}

.review-summary strong {
  color: var(--color-text-heading);
}

.technical-collapse {
  border-top: 1px solid var(--color-border);
}

.collapse-title {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--spacing-card);
  width: 100%;
  padding-right: var(--spacing-card);
}

.source-details {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: var(--spacing-card);
  padding: var(--spacing-card) 0;
}

.wide-field {
  grid-column: 1 / -1;
}

.artifact-expand {
  display: grid;
  gap: var(--spacing-card);
  padding: var(--spacing-card);
  background: var(--color-bg-page);
  border-radius: var(--radius-card);
}

.evidence-path {
  display: block;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.source-empty {
  display: grid;
  justify-items: center;
  gap: var(--spacing-card);
}

.source-upload {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto;
  align-items: center;
  gap: calc(var(--spacing-card) / 2);
  width: min(100%, 720px);
  padding: var(--spacing-card);
  background: var(--color-bg-page);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-card);
}

.file-input {
  min-width: 0;
  color: var(--color-text-primary);
  font-size: var(--font-size-body);
}

.field-hint {
  grid-column: 1 / -1;
  margin: 0;
  color: var(--color-text-muted);
  font-size: var(--font-size-caption);
  line-height: 1.5;
}

.source-file-feedback {
  grid-column: 1 / -1;
}

.danger-note {
  color: var(--color-danger);
  font-size: var(--font-size-caption);
}

.stack-cell {
  display: grid;
  gap: 4px;
}

@media (max-width: 1180px) {
  .review-workspace {
    grid-template-columns: 1fr;
  }

  .review-panel {
    position: static;
  }
}

@media (max-width: 900px) {
  .summary-grid,
  .source-details {
    grid-template-columns: 1fr;
  }

  .preview-grid {
    grid-template-columns: 1fr;
  }

  .wide-field {
    grid-column: auto;
  }

  .asset-summary-heading {
    flex-direction: column;
  }
}
</style>
