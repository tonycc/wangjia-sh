<template>
  <section class="ops-page render-detail-page">
    <el-alert
      v-if="errorMessage"
      :title="errorMessage"
      type="warning"
      show-icon
      :closable="false"
    />

    <div v-if="!job && !errorMessage" class="content-panel loading-panel">
      <el-skeleton :rows="8" animated />
    </div>

    <template v-if="job">
      <header class="job-hero">
        <div>
          <div class="hero-eyebrow">AI 渲染任务 · 全链路审计</div>
          <div class="hero-title-row">
            <h1>{{ job.floor_plan_snapshot?.community_name || "渲染任务详情" }}</h1>
            <el-tag :type="getStatusType(job.status)" effect="dark">
              {{ getStatusText(job.status) }}
            </el-tag>
          </div>
          <p>
            {{ job.floor_plan_snapshot?.name || "未返回户型" }}
            <span>·</span>
            {{ job.style_template?.name || "未返回风格" }}
            <span>·</span>
            <span class="code-text">{{ job.id }}</span>
          </p>
        </div>
        <el-button :loading="loading" @click="loadJob">刷新执行数据</el-button>
      </header>

      <div class="summary-grid">
        <div class="summary-card">
          <span>空间进度</span>
          <strong>{{ job.completed_scene_count }} / {{ job.scenes?.length ?? 0 }}</strong>
          <small>已完成空间</small>
        </div>
        <div class="summary-card">
          <span>中间产物</span>
          <strong>{{ totalArtifactCount }}</strong>
          <small>控制图与候选图</small>
        </div>
        <div class="summary-card">
          <span>质量报告</span>
          <strong>{{ totalQualityReportCount }}</strong>
          <small>Q0–Q3 执行记录</small>
        </div>
        <div class="summary-card">
          <span>总耗时</span>
          <strong class="duration-value">{{ formatDuration(job.created_at, job.updated_at) }}</strong>
          <small>{{ formatDateTime(job.updated_at) }} 更新</small>
        </div>
      </div>

      <div class="content-panel scene-workspace">
        <div class="panel-heading scene-heading">
          <div>
            <div class="panel-title">场景执行链路</div>
            <p>按空间查看冻结输入、中间产物、质量结论、恢复动作和最终交付。</p>
          </div>
          <el-tag effect="plain" type="info">
            {{ job.scenes?.length ?? 0 }} 个空间
          </el-tag>
        </div>

        <el-tabs v-model="activeSceneId" class="scene-tabs">
          <el-tab-pane
            v-for="scene in job.scenes ?? []"
            :key="scene.id"
            :name="scene.id"
          >
            <template #label>
              <span class="scene-tab-label">
                {{ scene.room_type }}
                <i :class="`scene-dot scene-dot--${scene.status.toLowerCase()}`" />
              </span>
            </template>
          </el-tab-pane>
        </el-tabs>

        <template v-if="activeScene">
          <div class="scene-meta-bar">
            <div>
              <strong>{{ activeScene.room_type }}</strong>
              <span class="code-text">{{ activeScene.id }}</span>
              <span v-if="activeScene.structure_room_id">
                结构房间 {{ activeScene.structure_room_id }}
              </span>
            </div>
            <div>
              <span>手动重试 {{ activeExecution?.retry_count ?? 0 }} 次</span>
              <el-tag :type="getSceneStatusType(activeScene.status)" effect="plain">
                {{ getSceneStatusText(activeScene.status) }}
              </el-tag>
              <el-button
                v-if="activeScene.status === 'FAILED'"
                type="warning"
                size="small"
                :loading="retryingSceneId === activeScene.id"
                @click="handleRetry(activeScene.id)"
              >
                重新生成
              </el-button>
            </div>
          </div>

          <div class="flow-rail" aria-label="渲染全流程">
            <div
              v-for="(step, index) in activeFlowSteps"
              :key="step.key"
              class="flow-step"
              :class="`flow-step--${step.state}`"
            >
              <div class="flow-step-index">{{ step.state === "done" ? "✓" : index + 1 }}</div>
              <div>
                <strong>{{ step.title }}</strong>
                <span>{{ step.description }}</span>
              </div>
            </div>
          </div>

          <div class="section-block">
            <div class="section-title-row">
              <div>
                <span class="section-kicker">01 · FROZEN INPUT</span>
                <h2>冻结输入</h2>
              </div>
              <el-tag
                :type="activeExecution?.scene_spec_snapshot ? 'success' : 'info'"
                effect="plain"
              >
                {{ activeExecution?.scene_spec_snapshot ? "快照已冻结" : "无快照" }}
              </el-tag>
            </div>

            <div class="input-grid">
              <article class="evidence-card">
                <div class="evidence-card-heading">
                  <div>
                    <strong>SceneSpec / 布局 / 相机</strong>
                    <span>不可变场景输入</span>
                  </div>
                  <span class="evidence-icon">S</span>
                </div>
                <template v-if="activeExecution?.scene_spec_snapshot">
                  <dl class="evidence-list">
                    <div>
                      <dt>快照 ID</dt>
                      <dd class="code-text" :title="activeExecution.scene_spec_snapshot.id">
                        {{ activeExecution.scene_spec_snapshot.id }}
                      </dd>
                    </div>
                    <div>
                      <dt>Schema / Revision</dt>
                      <dd>
                        v{{ activeExecution.scene_spec_snapshot.schema_version }}
                        · r{{ activeExecution.scene_spec_snapshot.revision }}
                      </dd>
                    </div>
                    <div>
                      <dt>内容 Hash</dt>
                      <dd class="code-text" :title="activeExecution.scene_spec_snapshot.content_hash">
                        {{ shortHash(activeExecution.scene_spec_snapshot.content_hash) }}
                      </dd>
                    </div>
                    <div>
                      <dt>相机来源</dt>
                      <dd>{{ getCameraSummary(activeScene, activeExecution.scene_spec_snapshot.spec) }}</dd>
                    </div>
                    <div>
                      <dt>布局对象</dt>
                      <dd>{{ getLayoutItemCount(activeExecution.scene_spec_snapshot.spec) }} 件</dd>
                    </div>
                  </dl>
                  <el-button size="small" plain @click="copyActiveSceneSpec">
                    复制 SceneSpec JSON
                  </el-button>
                  <el-collapse class="json-collapse">
                    <el-collapse-item title="查看完整 SceneSpec JSON">
                      <pre>{{ stringifyJson(activeExecution.scene_spec_snapshot.spec) }}</pre>
                    </el-collapse-item>
                  </el-collapse>
                </template>
                <div v-else class="empty-evidence">SceneSpec 输入快照不可用。</div>
              </article>

              <article class="evidence-card">
                <div class="evidence-card-heading">
                  <div>
                    <strong>模型与质量配置</strong>
                    <span>任务创建时冻结</span>
                  </div>
                  <span class="evidence-icon">M</span>
                </div>
                <template v-if="job.renderer_config_snapshot">
                  <dl class="evidence-list">
                    <div>
                      <dt>主模型</dt>
                      <dd>{{ getFrozenModelName(job.renderer_config_snapshot) }}</dd>
                    </div>
                    <div>
                      <dt>协议</dt>
                      <dd>{{ getFrozenModelProtocol(job.renderer_config_snapshot) }}</dd>
                    </div>
                    <div>
                      <dt>Q2 / Q3</dt>
                      <dd>{{ getQualityGateSummary(job.renderer_config_snapshot) }}</dd>
                    </div>
                    <div>
                      <dt>恢复模式</dt>
                      <dd>{{ getRecoveryMode(job.renderer_config_snapshot) }}</dd>
                    </div>
                  </dl>
                  <el-collapse class="json-collapse">
                    <el-collapse-item title="查看完整冻结配置 JSON">
                      <pre>{{ stringifyJson(job.renderer_config_snapshot) }}</pre>
                    </el-collapse-item>
                  </el-collapse>
                </template>
                <div v-else class="empty-evidence">模型配置快照不可用。</div>
              </article>
            </div>
          </div>

          <div class="section-block">
            <div class="section-title-row">
              <div>
                <span class="section-kicker">02 · CONTROL BUNDLE</span>
                <h2>ControlBundle 中间产物</h2>
              </div>
              <el-tag effect="plain" type="info">
                {{ activeControlMaps.length }} 张实发控制图
              </el-tag>
            </div>

            <div v-if="activeControlMaps.length" class="artifact-grid">
              <article
                v-for="controlMap in activeControlMaps"
                :key="`${controlMap.generation_attempt_id}-${controlMap.role}-${controlMap.content_hash}`"
                class="artifact-card"
              >
                <el-image
                  v-if="controlMap.image_url"
                  :src="controlMap.image_url"
                  :preview-src-list="[controlMap.image_url]"
                  preview-teleported
                  fit="cover"
                  class="artifact-image"
                >
                  <template #error>
                    <div class="artifact-placeholder">控制图预览已失效</div>
                  </template>
                </el-image>
                <div v-else class="artifact-placeholder">控制图未开放预览</div>
                <div class="artifact-body">
                  <div>
                    <strong>{{ getControlMapName(controlMap.role) }}</strong>
                    <el-tag size="small" effect="plain">
                      {{ controlMap.delivery }}
                    </el-tag>
                  </div>
                  <span>生成调用 #{{ controlMap.generation_attempt_no ?? "-" }}</span>
                  <code :title="controlMap.content_hash">
                    {{ shortHash(controlMap.content_hash) }}
                  </code>
                </div>
              </article>
            </div>
            <div v-else class="empty-state">暂无已留档的 ControlBundle 控制图。</div>
          </div>

          <div class="section-block">
            <div class="section-title-row">
              <div>
                <span class="section-kicker">03 · CANDIDATES</span>
                <h2>候选生成与恢复产物</h2>
              </div>
              <el-tag effect="plain" type="info">
                {{ activeAssets.length }} 个候选
              </el-tag>
            </div>

            <div v-if="activeAssets.length" class="candidate-grid">
              <article
                v-for="(asset, index) in activeAssets"
                :key="asset.id"
                class="candidate-card"
                :class="{ 'candidate-card--selected': asset.status === 'selected' }"
              >
                <div class="candidate-image-wrap">
                  <el-image
                    v-if="isPreviewableImage(asset.image_url)"
                    :src="asset.image_url"
                    :preview-src-list="previewableAssetUrls"
                    :initial-index="previewableAssetUrls.indexOf(asset.image_url)"
                    preview-teleported
                    fit="cover"
                    class="candidate-image"
                  />
                  <div v-else class="artifact-placeholder">
                    {{ getAssetUrlScheme(asset.image_url) }}
                  </div>
                  <div class="candidate-badges">
                    <span class="candidate-label">{{ getCandidateLabel(asset, index) }}</span>
                    <el-tag
                      :type="getAssetStatusType(asset.status)"
                      effect="dark"
                      size="small"
                    >
                      {{ getAssetStatusText(asset.status) }}
                    </el-tag>
                  </div>
                </div>
                <div class="candidate-body">
                  <div>
                    <strong>{{ getVariantText(asset.variant) }}</strong>
                    <span>{{ asset.width }} × {{ asset.height }}</span>
                  </div>
                  <dl>
                    <div>
                      <dt>资产 ID</dt>
                      <dd class="code-text">{{ shortHash(asset.id) }}</dd>
                    </div>
                    <div>
                      <dt>外部请求</dt>
                      <dd class="code-text">{{ asset.provider_request_id || "无" }}</dd>
                    </div>
                    <div>
                      <dt>内容 Hash</dt>
                      <dd class="code-text">{{ shortHash(asset.content_hash) }}</dd>
                    </div>
                  </dl>
                </div>
              </article>
            </div>
            <div v-else class="empty-state">尚未生成候选图。</div>
          </div>

          <div class="section-block">
            <div class="section-title-row">
              <div>
                <span class="section-kicker">04 · QUALITY GATE</span>
                <h2>Q0–Q3 质量检查</h2>
              </div>
              <div class="quality-summary">
                <span class="quality-pass">{{ qualityDecisionCount("PASS") }} PASS</span>
                <span class="quality-fail">{{ qualityDecisionCount("FAIL") }} FAIL</span>
                <span>{{ qualityDecisionCount("UNKNOWN") }} UNKNOWN</span>
              </div>
            </div>

            <div v-if="activeQualityReports.length" class="quality-list">
              <article
                v-for="report in activeQualityReports"
                :key="report.id"
                class="quality-card"
              >
                <div class="quality-card-main">
                  <div class="quality-stage">
                    <span>{{ getQualityStage(report.report_type) }}</span>
                    <div>
                      <strong>{{ getQualityReportName(report.report_type) }}</strong>
                      <small>{{ report.mode }} · {{ report.policy_version }}</small>
                    </div>
                  </div>
                  <el-tag :type="getDecisionType(report.decision)" effect="dark">
                    {{ report.decision }}
                  </el-tag>
                </div>
                <div class="quality-card-meta">
                  <span>
                    候选
                    <code>{{ getCandidateNameByAssetId(report.asset_id) }}</code>
                  </span>
                  <span>
                    报告
                    <code :title="report.report_hash">{{ shortHash(report.report_hash) }}</code>
                  </span>
                  <span>{{ formatDateTime(report.created_at) }}</span>
                </div>
                <div v-if="report.issues?.length" class="issue-list">
                  <span
                    v-for="(issue, issueIndex) in report.issues"
                    :key="`${report.id}-${issueIndex}`"
                  >
                    {{ getIssueCode(issue) }}
                  </span>
                </div>
                <el-collapse class="json-collapse compact-collapse">
                  <el-collapse-item title="指标、问题与规则版本">
                    <pre>{{ stringifyJson({
                      metrics: report.metrics,
                      issues: report.issues,
                      rule_versions: report.rule_versions,
                      input_hashes: report.input_hashes,
                    }) }}</pre>
                  </el-collapse-item>
                </el-collapse>
              </article>
            </div>
            <div v-else class="empty-state">该场景尚无质量报告。</div>
          </div>

          <div class="section-block two-column-section">
            <div>
              <div class="section-title-row">
                <div>
                  <span class="section-kicker">05 · EXECUTION</span>
                  <h2>执行调用</h2>
                </div>
                <el-tag effect="plain" type="info">{{ activeAttempts.length }} 次</el-tag>
              </div>
              <div v-if="activeAttempts.length" class="attempt-list">
                <article
                  v-for="attempt in activeAttempts"
                  :key="attempt.id"
                  class="attempt-card"
                >
                  <div class="attempt-index">#{{ attempt.attempt_no }}</div>
                  <div class="attempt-content">
                    <div>
                      <strong>{{ getAttemptTypeText(attempt.attempt_type) }}</strong>
                      <el-tag
                        :type="getAttemptStatusType(attempt.status)"
                        effect="plain"
                        size="small"
                      >
                        {{ attempt.status }}
                      </el-tag>
                    </div>
                    <span>
                      {{ attempt.model_name || "未记录模型" }}
                      · {{ formatMilliseconds(attempt.duration_ms) }}
                    </span>
                    <small class="code-text">
                      {{ attempt.provider_request_id || attempt.error_code || "无外部请求 ID" }}
                    </small>
                    <el-collapse v-if="attempt.prompt || attempt.usage" class="json-collapse compact-collapse">
                      <el-collapse-item title="Prompt 与调用数据">
                        <div v-if="attempt.prompt" class="prompt-block">{{ attempt.prompt }}</div>
                        <pre>{{ stringifyJson({
                          usage: attempt.usage,
                          unit_price_snapshot: attempt.unit_price_snapshot,
                          model_params: attempt.model_params,
                          runtime_version: attempt.runtime_version,
                        }) }}</pre>
                      </el-collapse-item>
                    </el-collapse>
                  </div>
                </article>
              </div>
              <div v-else class="empty-state">尚未发起模型调用。</div>
            </div>

            <div>
              <div class="section-title-row">
                <div>
                  <span class="section-kicker">06 · RECOVERY</span>
                  <h2>修复与候选裁决</h2>
                </div>
                <el-tag effect="plain" type="info">
                  {{ activeRecoveryDecisions.length }} 条
                </el-tag>
              </div>
              <div v-if="activeRecoveryDecisions.length" class="decision-list">
                <article
                  v-for="decision in activeRecoveryDecisions"
                  :key="decision.id"
                  class="decision-card"
                >
                  <div class="decision-line">
                    <span class="decision-action">{{ getRecoveryActionText(decision.action) }}</span>
                    <el-tag :type="getRecoveryActionType(decision.action)" effect="plain">
                      {{ decision.mode }}
                    </el-tag>
                  </div>
                  <p>{{ decision.reason_code }}</p>
                  <dl>
                    <div>
                      <dt>源候选</dt>
                      <dd>{{ getCandidateNameByAssetId(decision.source_asset_id) }}</dd>
                    </div>
                    <div>
                      <dt>质量证据</dt>
                      <dd>{{ decision.quality_report_ids?.length ?? 0 }} 份报告</dd>
                    </div>
                    <div>
                      <dt>时间</dt>
                      <dd>{{ formatDateTime(decision.created_at) }}</dd>
                    </div>
                  </dl>
                  <el-collapse class="json-collapse compact-collapse">
                    <el-collapse-item title="查看决策证据">
                      <pre>{{ stringifyJson({
                        decision: decision.decision,
                        provenance: decision.provenance,
                        decision_hash: decision.decision_hash,
                        policy_hash: decision.policy_hash,
                      }) }}</pre>
                    </el-collapse-item>
                  </el-collapse>
                </article>
              </div>
              <div v-else class="empty-state">未触发局部修复或全局重生成。</div>
            </div>
          </div>

          <div class="section-block final-section">
            <div class="section-title-row">
              <div>
                <span class="section-kicker">07 · FINAL RESULT</span>
                <h2>最终执行结果</h2>
              </div>
            </div>
            <div v-if="activeSelectedAsset" class="final-result final-result--success">
              <el-image
                v-if="isPreviewableImage(activeSelectedAsset.image_url)"
                :src="activeSelectedAsset.image_url"
                :preview-src-list="[activeSelectedAsset.image_url]"
                preview-teleported
                fit="cover"
                class="final-image"
              />
              <div v-else class="artifact-placeholder final-image">最终图片预览不可用</div>
              <div class="final-copy">
                <div class="final-icon">✓</div>
                <div>
                  <span>唯一 selected 已确认</span>
                  <h3>{{ getCandidateNameByAssetId(activeSelectedAsset.id) }} 已交付小程序</h3>
                  <p>
                    资产状态与场景 selected 指针一致。其他候选仅保留作审计，
                    不会向 C 端回退展示。
                  </p>
                </div>
                <dl>
                  <div>
                    <dt>Selected Asset</dt>
                    <dd class="code-text">{{ activeSelectedAsset.id }}</dd>
                  </div>
                  <div>
                    <dt>变体</dt>
                    <dd>{{ getVariantText(activeSelectedAsset.variant) }}</dd>
                  </div>
                </dl>
              </div>
            </div>
            <div v-else-if="activeScene.status === 'FAILED'" class="final-result final-result--failed">
              <div class="final-icon">!</div>
              <div>
                <span>稳定失败</span>
                <h3>{{ activeScene.failure_reason || job.failure_summary || "没有合格候选" }}</h3>
                <p>
                  {{ activeScene.failure_code || "未返回失败码" }}
                  · {{ activeScene.failure_origin || "未返回归因" }}
                </p>
              </div>
            </div>
            <div v-else class="final-result final-result--pending">
              <div class="final-icon">…</div>
              <div>
                <span>执行中</span>
                <h3>尚未产生唯一 selected</h3>
                <p>候选生成、质量检查或裁决仍在进行。</p>
              </div>
            </div>
          </div>
        </template>
      </div>

      <div class="detail-grid">
        <div class="content-panel">
          <div class="panel-title">任务基础信息</div>
          <el-descriptions :column="1" border>
            <el-descriptions-item label="用户 ID">
              <span class="sensitive-text">{{ job.user_id }}</span>
            </el-descriptions-item>
            <el-descriptions-item label="创建时间">{{ formatDateTime(job.created_at) }}</el-descriptions-item>
            <el-descriptions-item label="更新时间">{{ formatDateTime(job.updated_at) }}</el-descriptions-item>
            <el-descriptions-item label="失败摘要">{{ job.failure_summary || "无" }}</el-descriptions-item>
            <el-descriptions-item label="户型快照">
              <el-link
                v-if="job.floor_plan_snapshot?.raw_snapshot_url"
                :href="job.floor_plan_snapshot.raw_snapshot_url"
                target="_blank"
                type="primary"
              >
                查看原始户型快照
              </el-link>
              <span v-else>未返回</span>
            </el-descriptions-item>
            <el-descriptions-item label="结构快照">
              <el-link
                v-if="job.structure_snapshot?.raw_snapshot_url"
                :href="job.structure_snapshot.raw_snapshot_url"
                target="_blank"
                type="primary"
              >
                查看原始结构快照
              </el-link>
              <span v-else>未返回</span>
            </el-descriptions-item>
            <el-descriptions-item label="结构快照 ID">
              <span class="code-text">{{ job.structure_snapshot?.id || "未返回" }}</span>
            </el-descriptions-item>
            <el-descriptions-item label="结构版本">
              <template v-if="job.structure_snapshot">
                <el-tag
                  :type="job.structure_snapshot.source_structure_snapshot_id ? 'warning' : 'info'"
                  effect="plain"
                >
                  {{ job.structure_snapshot.source_structure_snapshot_id ? "用户派生快照" : "原始快照" }}
                </el-tag>
                <span class="structure-revision">
                  修订 {{ job.structure_snapshot.edit_revision ?? 0 }}
                </span>
              </template>
              <span v-else>未返回</span>
            </el-descriptions-item>
            <el-descriptions-item
              v-if="job.structure_snapshot?.source_structure_snapshot_id"
              label="父结构快照"
            >
              <span class="code-text">{{ job.structure_snapshot.source_structure_snapshot_id }}</span>
            </el-descriptions-item>
            <el-descriptions-item
              v-if="job.structure_snapshot?.source_structure_snapshot_id"
              label="墙体编辑操作"
            >
              {{ job.structure_snapshot.edit_operations?.length ?? 0 }} 项
            </el-descriptions-item>
          </el-descriptions>
        </div>
        <div class="content-panel">
          <div class="panel-heading">
            <div class="panel-title">户型结构预览</div>
            <el-tag effect="plain" type="info">
              房间 {{ job.structure_snapshot?.rooms?.length ?? 0 }}
            </el-tag>
          </div>
          <StructurePreview :structure="job.structure_snapshot ?? null" />
        </div>
      </div>
    </template>
  </section>
</template>

<script setup lang="ts">
import { ElMessage } from "element-plus";
import { computed, onMounted, ref, watch } from "vue";
import { useRoute } from "vue-router";

import {
  getAdminRenderJob,
  getErrorMessage,
  retryRenderScene,
  type AdminRenderJobDetail,
  type RenderAsset,
  type RenderAttemptDetail,
  type RenderControlMapArtifact,
  type RenderJobStatus,
  type RenderQualityReportDetail,
  type RenderRecoveryDecisionDetail,
  type RenderScene,
  type RenderSceneExecutionDetail,
  type RenderSceneStatus,
} from "../../api/client";
import StructurePreview from "./structure-preview.vue";

type FlowState = "active" | "done" | "failed" | "skipped" | "waiting";

interface FlowStep {
  key: string;
  title: string;
  description: string;
  state: FlowState;
}

const route = useRoute();
const jobId = computed(() => String(route.params.id ?? ""));
const job = ref<AdminRenderJobDetail | null>(null);
const activeSceneId = ref("");
const errorMessage = ref("");
const retryingSceneId = ref("");
const loading = ref(false);
let currentRequestId = 0;

const executionByScene = computed(() => new Map(
  (job.value?.execution_details ?? []).map((detail) => [detail.scene_id, detail]),
));

const activeScene = computed<RenderScene | null>(() => (
  job.value?.scenes?.find((scene) => scene.id === activeSceneId.value)
  ?? job.value?.scenes?.[0]
  ?? null
));

const activeExecution = computed<RenderSceneExecutionDetail | null>(() => (
  activeScene.value ? executionByScene.value.get(activeScene.value.id) ?? null : null
));

const activeAssets = computed<RenderAsset[]>(() => activeScene.value?.assets ?? []);
const activeAttempts = computed<RenderAttemptDetail[]>(() => activeExecution.value?.attempts ?? []);
const activeControlMaps = computed<RenderControlMapArtifact[]>(() => activeExecution.value?.control_maps ?? []);
const activeQualityReports = computed<RenderQualityReportDetail[]>(() => activeExecution.value?.quality_reports ?? []);
const activeRecoveryDecisions = computed<RenderRecoveryDecisionDetail[]>(() => activeExecution.value?.recovery_decisions ?? []);

const activeSelectedAsset = computed<RenderAsset | null>(() => {
  const selectedId = activeExecution.value?.selected_asset_id;
  return activeAssets.value.find((asset) => asset.id === selectedId)
    ?? activeAssets.value.find((asset) => asset.status === "selected")
    ?? null;
});

const previewableAssetUrls = computed(() => (
  activeAssets.value
    .map((asset) => asset.image_url)
    .filter((url) => isPreviewableImage(url))
));

const totalArtifactCount = computed(() => (
  (job.value?.scenes ?? []).reduce((total, scene) => total + (scene.assets?.length ?? 0), 0)
  + (job.value?.execution_details ?? []).reduce(
    (total, detail) => total + (detail.control_maps?.length ?? 0),
    0,
  )
));

const totalQualityReportCount = computed(() => (
  (job.value?.execution_details ?? []).reduce(
    (total, detail) => total + (detail.quality_reports?.length ?? 0),
    0,
  )
));

const activeFlowSteps = computed<FlowStep[]>(() => {
  const scene = activeScene.value;
  const execution = activeExecution.value;
  if (!scene) {
    return [];
  }
  const assets = scene.assets ?? [];
  const hasPrimary = assets.some((asset) => asset.variant === "ai_primary");
  const hasRecoveryAsset = assets.some(
    (asset) => asset.variant === "ai_repaired" || asset.variant === "ai_regenerated",
  );
  const hasReports = (execution?.quality_reports?.length ?? 0) > 0;
  const hasDecision = (execution?.recovery_decisions?.length ?? 0) > 0;
  const selected = activeSelectedAsset.value;
  const failed = scene.status === "FAILED";
  const rendering = scene.status === "RENDERING";

  return [
    {
      key: "frozen",
      title: "冻结输入",
      description: execution?.scene_spec_snapshot ? "SceneSpec 已冻结" : "等待输入快照",
      state: execution?.scene_spec_snapshot ? "done" : failed ? "failed" : "waiting",
    },
    {
      key: "bundle",
      title: "ControlBundle",
      description: execution?.control_maps?.length
        ? `${execution.control_maps.length} 张控制图`
        : "等待控制图",
      state: execution?.control_maps?.length ? "done" : failed ? "failed" : "waiting",
    },
    {
      key: "candidate",
      title: "候选 A",
      description: hasPrimary ? "主候选已生成" : "等待主生成",
      state: hasPrimary ? "done" : rendering ? "active" : failed ? "failed" : "waiting",
    },
    {
      key: "quality",
      title: "Q0–Q3",
      description: hasReports ? `${execution?.quality_reports?.length} 份质量报告` : "等待质检",
      state: hasReports ? "done" : rendering ? "active" : failed ? "failed" : "waiting",
    },
    {
      key: "recovery",
      title: "修复 / 重生成",
      description: hasRecoveryAsset || hasDecision ? "恢复路径有记录" : "未触发恢复",
      state: hasRecoveryAsset || hasDecision ? "done" : selected ? "skipped" : failed ? "failed" : "waiting",
    },
    {
      key: "decision",
      title: "候选裁决",
      description: selected ? "唯一 selected" : failed ? "无合格候选" : "等待裁决",
      state: selected ? "done" : failed ? "failed" : "waiting",
    },
    {
      key: "delivery",
      title: "最终结果",
      description: selected ? "已交付小程序" : failed ? "稳定失败" : "等待交付",
      state: selected ? "done" : failed ? "failed" : "waiting",
    },
  ];
});

function getStatusText(status: RenderJobStatus): string {
  const textMap: Record<RenderJobStatus, string> = {
    CREATED: "已创建",
    EXPIRED: "已过期",
    FAILED: "失败",
    PARTIAL_READY: "部分成功",
    PLAN_RESOLVED: "户型已解析",
    QUEUED: "排队中",
    RENDERING: "生成中",
    STRUCTURE_READY: "结构就绪",
    SUCCEEDED: "成功",
  };
  return textMap[status];
}

function getStatusType(status: RenderJobStatus): "danger" | "info" | "primary" | "success" | "warning" {
  if (status === "SUCCEEDED") return "success";
  if (status === "FAILED" || status === "EXPIRED") return "danger";
  if (status === "PARTIAL_READY") return "warning";
  if (status === "QUEUED" || status === "RENDERING") return "primary";
  return "info";
}

function getSceneStatusText(status: RenderSceneStatus): string {
  const textMap: Record<RenderSceneStatus, string> = {
    FAILED: "失败",
    PENDING: "等待中",
    RENDERING: "生成中",
    SUCCEEDED: "成功",
  };
  return textMap[status];
}

function getSceneStatusType(status: RenderSceneStatus): "danger" | "info" | "primary" | "success" {
  if (status === "SUCCEEDED") return "success";
  if (status === "FAILED") return "danger";
  if (status === "RENDERING") return "primary";
  return "info";
}

function getAssetStatusText(status: string): string {
  return {
    candidate: "候选",
    rejected: "已淘汰",
    selected: "SELECTED",
  }[status] ?? status;
}

function getAssetStatusType(status: string): "danger" | "info" | "success" | "warning" {
  if (status === "selected") return "success";
  if (status === "rejected") return "danger";
  return "warning";
}

function getVariantText(variant: string): string {
  return {
    ai_primary: "AI 主生成",
    ai_regenerated: "全局重生成",
    ai_repaired: "单 bbox 局部修复",
  }[variant] ?? variant;
}

function getCandidateLabel(asset: RenderAsset, index: number): string {
  if (asset.variant === "ai_repaired") return "候选 B";
  if (asset.variant === "ai_regenerated") return "候选 A2";
  const primaryIndex = activeAssets.value
    .filter((item) => item.variant === "ai_primary")
    .findIndex((item) => item.id === asset.id);
  return primaryIndex > 0 ? `候选 A${primaryIndex + 1}` : index === 0 ? "候选 A" : "候选 A";
}

function getCandidateNameByAssetId(assetId: string): string {
  const asset = activeAssets.value.find((item) => item.id === assetId);
  if (!asset) return shortHash(assetId);
  return getCandidateLabel(asset, activeAssets.value.indexOf(asset));
}

function getControlMapName(role: string): string {
  return {
    depth: "深度图",
    instance: "家具实例图",
    semantic: "Semantic 语义图",
    style_ref: "风格参考图",
    whitebox: "白模控制图",
  }[role] ?? role;
}

function getQualityStage(reportType: string): string {
  return reportType === "semantic" ? "Q3" : "Q0–Q2";
}

function getQualityReportName(reportType: string): string {
  return reportType === "semantic" ? "语义与结构一致性检查" : "输入、技术与确定性检查";
}

function getDecisionType(decision: string): "danger" | "info" | "success" | "warning" {
  if (decision === "PASS") return "success";
  if (decision === "FAIL") return "danger";
  return decision === "UNKNOWN" ? "warning" : "info";
}

function qualityDecisionCount(decision: string): number {
  return activeQualityReports.value.filter((report) => report.decision === decision).length;
}

function getIssueCode(issue: Record<string, unknown>): string {
  const code = issue.code ?? issue.issue_code ?? issue.message;
  return typeof code === "string" && code ? code : "未命名问题";
}

function getAttemptTypeText(type: string): string {
  return type === "quality_vlm" ? "Q3 质量模型" : "候选图片生成";
}

function getAttemptStatusType(status: string): "danger" | "info" | "primary" | "success" | "warning" {
  if (status === "SUCCEEDED") return "success";
  if (status === "FAILED" || status === "QUALITY_REJECTED" || status === "INTERRUPTED") return "danger";
  if (status === "RUNNING") return "primary";
  return "info";
}

function getRecoveryActionText(action: string): string {
  return {
    ACCEPT_PRIMARY: "接受主候选",
    DEFER: "延后裁决",
    FAIL: "稳定失败",
    GLOBAL_REGENERATE: "全局重生成 A2",
    LOCAL_BBOX_REPAIR: "单 bbox 局部修复 B",
    USE_BACKUP_MODEL: "备用模型重生成",
  }[action] ?? action;
}

function getRecoveryActionType(action: string): "danger" | "info" | "success" | "warning" {
  if (action === "ACCEPT_PRIMARY") return "success";
  if (action === "FAIL") return "danger";
  if (action === "DEFER") return "info";
  return "warning";
}

function getFrozenModelName(snapshot: Record<string, unknown>): string {
  const model = asRecord(snapshot.model);
  return stringValue(model.model) || stringValue(model.model_id) || "未返回";
}

function getFrozenModelProtocol(snapshot: Record<string, unknown>): string {
  return stringValue(asRecord(snapshot.model).protocol) || "未返回";
}

function getQualityGateSummary(snapshot: Record<string, unknown>): string {
  const gate = asRecord(snapshot.quality_gate);
  if (!Object.keys(gate).length) {
    return "历史默认 enforce / enforce";
  }
  return `${stringValue(gate.q2_mode) || "-"} / ${stringValue(gate.q3_mode) || "-"}`;
}

function getRecoveryMode(snapshot: Record<string, unknown>): string {
  return stringValue(asRecord(snapshot.recovery).mode) || "未返回";
}

function getLayoutItemCount(spec: Record<string, unknown>): number {
  const design = asRecord(spec.design);
  const furnitureInstances = design.furniture_instances;
  if (Array.isArray(furnitureInstances)) {
    return furnitureInstances.length;
  }
  const items = asRecord(spec.layout).items;
  return Array.isArray(items) ? items.length : 0;
}

function getCameraSummary(scene: RenderScene, spec: Record<string, unknown>): string {
  const camera = Object.keys(asRecord(spec.presentation)).length
    ? asRecord(asRecord(spec.presentation).camera)
    : asRecord(spec.camera);
  const source = stringValue(camera.source);
  if (source) {
    return {
      derived_geometry: "几何推导机位",
      layout_solver: "布局求解机位",
      source_snapshot: "结构快照机位",
      system_default: "系统默认机位",
      user_override: "用户选定机位",
    }[source] ?? source;
  }
  if (scene.camera_params) return "用户选定机位";
  return Object.keys(camera).length ? "SceneSpec 冻结机位" : "机位快照不可用";
}

function asRecord(value: unknown): Record<string, unknown> {
  return value && typeof value === "object" && !Array.isArray(value)
    ? value as Record<string, unknown>
    : {};
}

function stringValue(value: unknown): string {
  return typeof value === "string" ? value : "";
}

function shortHash(value: string | null | undefined): string {
  if (!value) return "未返回";
  return value.length > 16 ? `${value.slice(0, 8)}…${value.slice(-6)}` : value;
}

function stringifyJson(value: unknown): string {
  return JSON.stringify(value, null, 2);
}

async function copyActiveSceneSpec(): Promise<void> {
  const spec = activeExecution.value?.scene_spec_snapshot?.spec;
  if (!spec) return;
  try {
    await navigator.clipboard.writeText(stringifyJson(spec));
    ElMessage.success("SceneSpec JSON 已复制");
  } catch {
    ElMessage.error("复制失败，请展开 JSON 后手动复制");
  }
}

function isPreviewableImage(imageUrl: string): boolean {
  return /^(https?:\/\/|data:image\/|\/)/.test(imageUrl);
}

function getAssetUrlScheme(imageUrl: string): string {
  const [scheme] = imageUrl.split(":");
  return scheme && scheme !== imageUrl ? `${scheme}:// 图片不可预览` : "图片预览不可用";
}

function formatDateTime(value: string | null | undefined): string {
  if (!value) return "未返回";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "未返回";
  return date.toLocaleString("zh-CN", { hour12: false });
}

function formatDuration(start: string | null | undefined, end: string | null | undefined): string {
  if (!start || !end) return "未返回";
  const startTime = new Date(start).getTime();
  const endTime = new Date(end).getTime();
  if (Number.isNaN(startTime) || Number.isNaN(endTime) || endTime < startTime) return "未返回";
  return formatMilliseconds(endTime - startTime);
}

function formatMilliseconds(value: number | null | undefined): string {
  if (value === null || value === undefined || value < 0) return "未返回";
  const totalSeconds = Math.floor(value / 1000);
  if (totalSeconds < 60) return `${Math.max(totalSeconds, 0)} 秒`;
  const minutes = Math.floor(totalSeconds / 60);
  if (minutes < 60) return `${minutes} 分 ${totalSeconds % 60} 秒`;
  return `${Math.floor(minutes / 60)} 小时 ${minutes % 60} 分`;
}

async function loadJob(): Promise<void> {
  const requestId = currentRequestId + 1;
  currentRequestId = requestId;
  errorMessage.value = "";
  loading.value = true;

  try {
    const nextJob = await getAdminRenderJob(jobId.value);
    if (requestId !== currentRequestId) return;
    job.value = nextJob;
    const sceneIds = new Set((nextJob.scenes ?? []).map((scene) => scene.id));
    if (!sceneIds.has(activeSceneId.value)) {
      activeSceneId.value = nextJob.scenes?.[0]?.id ?? "";
    }
  } catch (error) {
    if (requestId !== currentRequestId) return;
    job.value = null;
    errorMessage.value = getErrorMessage(error, "渲染任务详情加载失败");
  } finally {
    if (requestId === currentRequestId) loading.value = false;
  }
}

async function handleRetry(sceneId: string): Promise<void> {
  retryingSceneId.value = sceneId;
  errorMessage.value = "";
  try {
    await retryRenderScene(sceneId);
    ElMessage.success("失败场景已重新入队");
    await loadJob();
  } catch (error) {
    errorMessage.value = getErrorMessage(error, "场景重试失败");
  } finally {
    retryingSceneId.value = "";
  }
}

onMounted(() => {
  void loadJob();
});

watch(jobId, () => {
  void loadJob();
});
</script>

<style scoped>
.render-detail-page {
  color: #374151;
}

.loading-panel {
  min-height: 420px;
}

.job-hero {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 24px;
  padding: 22px 24px;
  color: #F8FAFC;
  background:
    radial-gradient(circle at 84% 20%, rgb(37 99 235 / 32%), transparent 28%),
    linear-gradient(135deg, #111827 0%, #172554 100%);
  border: 1px solid #1F2937;
  border-radius: 12px;
  box-shadow: 0 12px 30px rgb(15 23 42 / 12%);
}

.hero-eyebrow {
  margin-bottom: 8px;
  color: #93C5FD;
  font-size: 11px;
  font-weight: 700;
  letter-spacing: 1.2px;
  text-transform: uppercase;
}

.hero-title-row {
  display: flex;
  align-items: center;
  gap: 12px;
}

.hero-title-row h1 {
  margin: 0;
  color: #FFFFFF;
  font-size: 24px;
  line-height: 1.3;
}

.job-hero p {
  display: flex;
  align-items: center;
  gap: 8px;
  margin: 8px 0 0;
  color: #CBD5E1;
  font-size: 13px;
}

.job-hero .code-text {
  color: #93C5FD;
}

.summary-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 14px;
}

.summary-card {
  display: grid;
  gap: 5px;
  padding: 16px 18px;
  background: #FFFFFF;
  border: 1px solid #E5E7EB;
  border-radius: 10px;
}

.summary-card span,
.summary-card small {
  color: #6B7280;
  font-size: 12px;
}

.summary-card strong {
  color: #111827;
  font-size: 24px;
  line-height: 1.2;
}

.summary-card .duration-value {
  font-size: 19px;
}

.scene-workspace {
  padding: 0;
  overflow: hidden;
}

.scene-heading {
  margin: 0;
  padding: 18px 20px 0;
}

.scene-heading .panel-title {
  margin: 0;
}

.scene-heading p {
  margin: 5px 0 0;
  color: #6B7280;
  font-size: 12px;
}

.scene-tabs {
  padding: 0 20px;
}

.scene-tab-label {
  display: inline-flex;
  align-items: center;
  gap: 7px;
}

.scene-dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
}

.scene-dot--succeeded { background: #10B981; }
.scene-dot--failed { background: #EF4444; }
.scene-dot--rendering { background: #2563EB; }
.scene-dot--pending { background: #9CA3AF; }

.scene-meta-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  padding: 12px 20px;
  background: #F8FAFC;
  border-block: 1px solid #E5E7EB;
}

.scene-meta-bar > div {
  display: flex;
  align-items: center;
  gap: 12px;
  min-width: 0;
  color: #6B7280;
  font-size: 12px;
}

.scene-meta-bar strong {
  color: #111827;
  font-size: 14px;
}

.flow-rail {
  display: grid;
  grid-template-columns: repeat(7, minmax(0, 1fr));
  gap: 0;
  padding: 20px;
  background: #FFFFFF;
  border-bottom: 1px solid #E5E7EB;
}

.flow-step {
  position: relative;
  display: grid;
  grid-template-columns: 24px minmax(0, 1fr);
  gap: 8px;
  padding-right: 14px;
}

.flow-step:not(:last-child)::after {
  position: absolute;
  top: 12px;
  right: 3px;
  left: calc(100% - 10px);
  height: 1px;
  background: #D1D5DB;
  content: "";
}

.flow-step-index {
  display: grid;
  width: 24px;
  height: 24px;
  place-items: center;
  color: #6B7280;
  background: #F3F4F6;
  border: 1px solid #D1D5DB;
  border-radius: 50%;
  font-size: 11px;
  font-weight: 700;
}

.flow-step > div:last-child {
  display: grid;
  align-content: start;
  gap: 4px;
  min-width: 0;
}

.flow-step strong {
  color: #374151;
  font-size: 12px;
}

.flow-step span {
  overflow: hidden;
  color: #9CA3AF;
  font-size: 10px;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.flow-step--done .flow-step-index {
  color: #FFFFFF;
  background: #10B981;
  border-color: #10B981;
}

.flow-step--done:not(:last-child)::after { background: #A7F3D0; }
.flow-step--active .flow-step-index {
  color: #FFFFFF;
  background: #2563EB;
  border-color: #2563EB;
  box-shadow: 0 0 0 4px #DBEAFE;
}
.flow-step--failed .flow-step-index {
  color: #FFFFFF;
  background: #EF4444;
  border-color: #EF4444;
}
.flow-step--failed strong { color: #B91C1C; }
.flow-step--skipped .flow-step-index {
  border-style: dashed;
}

.section-block {
  padding: 22px 20px;
  border-bottom: 1px solid #E5E7EB;
}

.section-block:last-child {
  border-bottom: 0;
}

.section-title-row {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 16px;
  margin-bottom: 14px;
}

.section-kicker {
  display: block;
  margin-bottom: 4px;
  color: #2563EB;
  font-size: 10px;
  font-weight: 700;
  letter-spacing: 0.9px;
}

.section-title-row h2 {
  margin: 0;
  color: #111827;
  font-size: 16px;
}

.input-grid,
.two-column-section {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 16px;
}

.evidence-card {
  min-width: 0;
  padding: 16px;
  background: #F8FAFC;
  border: 1px solid #E5E7EB;
  border-radius: 10px;
}

.evidence-card-heading {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 14px;
}

.evidence-card-heading > div:first-child {
  display: grid;
  gap: 4px;
}

.evidence-card-heading strong {
  color: #111827;
  font-size: 13px;
}

.evidence-card-heading span {
  color: #9CA3AF;
  font-size: 11px;
}

.evidence-icon {
  display: grid;
  width: 30px;
  height: 30px;
  place-items: center;
  color: #2563EB !important;
  background: #DBEAFE;
  border-radius: 8px;
  font-size: 13px !important;
  font-weight: 800;
}

.evidence-list,
.candidate-body dl,
.decision-card dl,
.final-copy dl {
  display: grid;
  gap: 8px;
  margin: 0;
}

.evidence-list > div,
.candidate-body dl > div,
.decision-card dl > div,
.final-copy dl > div {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 16px;
}

dt {
  color: #9CA3AF;
  font-size: 11px;
}

dd {
  margin: 0;
  color: #374151;
  font-size: 12px;
  text-align: right;
}

.json-collapse {
  margin-top: 12px;
  border-top: 1px solid #E5E7EB;
  border-bottom: 0;
}

.json-collapse :deep(.el-collapse-item__header) {
  height: 34px;
  color: #6B7280;
  background: transparent;
  border-bottom: 0;
  font-size: 11px;
}

.json-collapse :deep(.el-collapse-item__wrap) {
  background: transparent;
  border-bottom: 0;
}

.json-collapse pre {
  max-height: 320px;
  margin: 0;
  overflow: auto;
  color: #CBD5E1;
  background: #111827;
  border-radius: 7px;
  padding: 12px;
  font-family: "SFMono-Regular", Consolas, "Liberation Mono", monospace;
  font-size: 10px;
  line-height: 1.55;
  white-space: pre-wrap;
  word-break: break-all;
}

.compact-collapse {
  margin-top: 8px;
}

.empty-evidence,
.empty-state {
  display: grid;
  min-height: 72px;
  place-items: center;
  color: #9CA3AF;
  background: #F9FAFB;
  border: 1px dashed #D1D5DB;
  border-radius: 8px;
  font-size: 12px;
  text-align: center;
}

.artifact-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 14px;
}

.artifact-card {
  min-width: 0;
  overflow: hidden;
  background: #FFFFFF;
  border: 1px solid #E5E7EB;
  border-radius: 9px;
}

.artifact-image,
.artifact-placeholder {
  display: grid;
  width: 100%;
  height: 156px;
  place-items: center;
  color: #9CA3AF;
  background:
    linear-gradient(45deg, #F3F4F6 25%, transparent 25%),
    linear-gradient(-45deg, #F3F4F6 25%, transparent 25%),
    linear-gradient(45deg, transparent 75%, #F3F4F6 75%),
    linear-gradient(-45deg, transparent 75%, #F3F4F6 75%);
  background-color: #F9FAFB;
  background-position: 0 0, 0 8px, 8px -8px, -8px 0;
  background-size: 16px 16px;
  font-size: 11px;
}

.artifact-body {
  display: grid;
  gap: 7px;
  padding: 12px;
}

.artifact-body > div {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.artifact-body strong {
  color: #111827;
  font-size: 12px;
}

.artifact-body span,
.artifact-body code {
  color: #6B7280;
  font-size: 10px;
}

.candidate-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 14px;
}

.candidate-card {
  min-width: 0;
  overflow: hidden;
  background: #FFFFFF;
  border: 1px solid #E5E7EB;
  border-radius: 10px;
}

.candidate-card--selected {
  border-color: #10B981;
  box-shadow: 0 0 0 2px #D1FAE5;
}

.candidate-image-wrap {
  position: relative;
  background: #F3F4F6;
}

.candidate-image {
  display: block;
  width: 100%;
  height: 210px;
}

.candidate-badges {
  position: absolute;
  top: 10px;
  right: 10px;
  left: 10px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.candidate-label {
  padding: 4px 8px;
  color: #FFFFFF;
  background: rgb(17 24 39 / 82%);
  border-radius: 5px;
  font-size: 11px;
  font-weight: 700;
  backdrop-filter: blur(5px);
}

.candidate-body {
  display: grid;
  gap: 12px;
  padding: 13px;
}

.candidate-body > div:first-child {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
}

.candidate-body strong {
  color: #111827;
  font-size: 13px;
}

.candidate-body span {
  color: #9CA3AF;
  font-size: 11px;
}

.quality-summary {
  display: flex;
  align-items: center;
  gap: 12px;
  color: #9CA3AF;
  font-size: 11px;
}

.quality-pass { color: #059669; }
.quality-fail { color: #DC2626; }

.quality-list {
  display: grid;
  gap: 10px;
}

.quality-card {
  padding: 13px 14px;
  background: #F8FAFC;
  border: 1px solid #E5E7EB;
  border-radius: 9px;
}

.quality-card-main,
.quality-stage,
.decision-line {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}

.quality-stage {
  justify-content: flex-start;
}

.quality-stage > span {
  display: grid;
  min-width: 48px;
  height: 32px;
  place-items: center;
  color: #1D4ED8;
  background: #DBEAFE;
  border-radius: 7px;
  font-size: 11px;
  font-weight: 800;
}

.quality-stage > div {
  display: grid;
  gap: 3px;
}

.quality-stage strong {
  color: #111827;
  font-size: 12px;
}

.quality-stage small {
  color: #9CA3AF;
  font-size: 10px;
}

.quality-card-meta {
  display: flex;
  flex-wrap: wrap;
  gap: 8px 20px;
  margin-top: 10px;
  color: #9CA3AF;
  font-size: 10px;
}

.quality-card-meta code {
  margin-left: 4px;
  color: #4B5563;
}

.issue-list {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin-top: 10px;
}

.issue-list span {
  padding: 3px 7px;
  color: #B45309;
  background: #FEF3C7;
  border-radius: 5px;
  font-family: "SFMono-Regular", Consolas, monospace;
  font-size: 9px;
}

.two-column-section > div {
  min-width: 0;
}

.attempt-list,
.decision-list {
  display: grid;
  gap: 9px;
}

.attempt-card {
  display: grid;
  grid-template-columns: 34px minmax(0, 1fr);
  gap: 11px;
  padding: 12px;
  background: #F8FAFC;
  border: 1px solid #E5E7EB;
  border-radius: 8px;
}

.attempt-index {
  display: grid;
  width: 34px;
  height: 34px;
  place-items: center;
  color: #2563EB;
  background: #DBEAFE;
  border-radius: 8px;
  font-size: 11px;
  font-weight: 800;
}

.attempt-content {
  display: grid;
  gap: 5px;
  min-width: 0;
}

.attempt-content > div:first-child {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
}

.attempt-content strong {
  color: #111827;
  font-size: 12px;
}

.attempt-content > span,
.attempt-content > small {
  overflow: hidden;
  color: #6B7280;
  font-size: 10px;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.prompt-block {
  max-height: 180px;
  margin-bottom: 8px;
  overflow: auto;
  padding: 10px;
  color: #374151;
  background: #FFFFFF;
  border: 1px solid #E5E7EB;
  border-radius: 6px;
  font-size: 10px;
  line-height: 1.6;
}

.decision-card {
  padding: 13px;
  background: #F8FAFC;
  border: 1px solid #E5E7EB;
  border-radius: 8px;
}

.decision-action {
  color: #111827;
  font-size: 12px;
  font-weight: 700;
}

.decision-card p {
  margin: 7px 0 10px;
  color: #6B7280;
  font-family: "SFMono-Regular", Consolas, monospace;
  font-size: 10px;
}

.final-section {
  background: #F8FAFC;
}

.final-result {
  display: flex;
  align-items: center;
  gap: 18px;
  overflow: hidden;
  background: #FFFFFF;
  border: 1px solid #E5E7EB;
  border-radius: 10px;
}

.final-result--success {
  border-color: #A7F3D0;
}

.final-result--failed {
  padding: 20px;
  border-color: #FECACA;
  background: #FEF2F2;
}

.final-result--pending {
  padding: 20px;
  border-color: #BFDBFE;
  background: #EFF6FF;
}

.final-image {
  flex: 0 0 260px;
  width: 260px;
  height: 168px;
}

.final-copy {
  display: grid;
  flex: 1;
  grid-template-columns: 36px minmax(0, 1fr);
  gap: 14px;
  padding: 18px 20px 18px 0;
}

.final-icon {
  display: grid;
  width: 36px;
  height: 36px;
  place-items: center;
  color: #FFFFFF;
  background: #10B981;
  border-radius: 50%;
  font-size: 16px;
  font-weight: 800;
}

.final-result--failed .final-icon { background: #EF4444; }
.final-result--pending .final-icon { background: #2563EB; }

.final-copy > div:nth-child(2),
.final-result--failed > div:last-child,
.final-result--pending > div:last-child {
  min-width: 0;
}

.final-copy span,
.final-result--failed span,
.final-result--pending span {
  color: #059669;
  font-size: 10px;
  font-weight: 700;
  letter-spacing: 0.6px;
  text-transform: uppercase;
}

.final-result--failed span { color: #DC2626; }
.final-result--pending span { color: #2563EB; }

.final-copy h3,
.final-result--failed h3,
.final-result--pending h3 {
  margin: 4px 0 6px;
  color: #111827;
  font-size: 15px;
}

.final-copy p,
.final-result--failed p,
.final-result--pending p {
  margin: 0;
  color: #6B7280;
  font-size: 11px;
  line-height: 1.6;
}

.final-copy dl {
  grid-column: 2;
  padding-top: 10px;
  border-top: 1px solid #E5E7EB;
}

.detail-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 16px;
}

.structure-revision {
  margin-left: 10px;
  color: #6B7280;
  font-size: 12px;
}

@media (max-width: 1360px) {
  .flow-step {
    grid-template-columns: 22px minmax(0, 1fr);
    gap: 6px;
  }

  .flow-step-index {
    width: 22px;
    height: 22px;
  }

  .flow-step span {
    display: none;
  }
}
</style>
