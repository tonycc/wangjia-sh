<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { useRoute, useRouter } from "vue-router";
import { getErrorMessage } from "../../api/client";
import {
  addBrandPartyAccount,
  getBrandParty,
  getSupplierAnalysis,
  resetBrandPartyPassword,
  setBrandPartyAccountStatus,
  setBrandPartyStatus,
  updateBrandParty,
  supplierCategoryLabel,
  type BrandPartyDetail,
  type SupplierAnalysis,
  type SupplierCategory,
  type SupplierStockStatus,
} from "../../api/brandParty";
import {
  listMaterialBrands,
  listMaterialCategories,
  listMaterialProducts,
  type BrandItem,
  type CategoryItem,
  type ProductItem,
} from "../../api/material";
import { useLocalPagination } from "../../composables/useLocalPagination";

const route = useRoute();
const router = useRouter();
const loading = ref(false);
const error = ref("");
const notice = ref("");
const party = ref<BrandPartyDetail | null>(null);
const brands = ref<BrandItem[]>([]);
const products = ref<ProductItem[]>([]);
const categoryNames = ref(new Map<string, string>());
const editing = ref(false);
const saving = ref(false);
const form = ref({
  name: "",
  region: "",
  contactName: "",
  contactPhone: "",
  description: "",
  supplierCategory: "product" as SupplierCategory,
  stockStatus: "in_stock" as SupplierStockStatus,
  annualStandard: false,
});
const analysis = ref<SupplierAnalysis | null>(null);
const analysisError = ref("");

const activeTab = ref("accounts");
const accountDialog = ref(false);
const accountSubmitting = ref(false);
const accountError = ref("");
const accountForm = ref({ displayName: "", account: "", password: "" });

const {
  currentPage: brandPage,
  pageSize: brandPageSize,
  total: brandTotal,
  pagedItems: pagedBrands,
} = useLocalPagination(computed(() => brands.value));
const {
  currentPage: productPage,
  pageSize: productPageSize,
  total: productTotal,
  pagedItems: pagedProducts,
} = useLocalPagination(computed(() => products.value));

const brandNameById = computed(() => new Map(brands.value.map((brand) => [brand.id, brand.name])));
const productCountByBrand = computed(() => {
  const counts = new Map<string, number>();
  for (const product of products.value) {
    if (!product.brand_id) continue;
    counts.set(product.brand_id, (counts.get(product.brand_id) ?? 0) + 1);
  }
  return counts;
});

const partyId = () => String(route.params.id || "");

function flattenCategories(nodes: CategoryItem[], trail: string[] = [], names = new Map<string, string>()) {
  for (const node of nodes) {
    const path = [...trail, node.name];
    names.set(node.id, path.join(" / "));
    if (node.children.length > 0) flattenCategories(node.children, path, names);
  }
  return names;
}

function categoryLabel(categoryId: string | null) {
  if (!categoryId) return "—";
  return categoryNames.value.get(categoryId) || "—";
}

function brandLabel(brandId: string | null) {
  if (!brandId) return "—";
  return brandNameById.value.get(brandId) || "—";
}

async function load() {
  const id = partyId();
  if (!id) return;
  loading.value = true;
  error.value = "";
  editing.value = false;
  try {
    const detail = await getBrandParty(id);
    party.value = detail;
    if (route.query.category !== detail.supplier_category) {
      await router.replace({ query: { ...route.query, category: detail.supplier_category } });
    }
    form.value = {
      name: detail.name,
      region: detail.region || "",
      contactName: detail.contact_name || "",
      contactPhone: detail.contact_phone || "",
      description: detail.description || "",
      supplierCategory: detail.supplier_category,
      stockStatus: detail.stock_status,
      annualStandard: detail.is_annual_standard,
    };
    const [brandResult, productResult, categoryResult] = await Promise.all([
      listMaterialBrands({ brand_party_id: id }),
      listMaterialProducts({ brand_party_id: id }),
      listMaterialCategories(),
    ]);
    brands.value = brandResult.brands;
    products.value = productResult.products;
    categoryNames.value = flattenCategories(categoryResult.categories);
    analysisError.value = "";
    try {
      analysis.value = await getSupplierAnalysis(id);
    } catch (err) {
      analysis.value = null;
      analysisError.value = getErrorMessage(err, "加载分析失败");
    }
  } catch (err) {
    error.value = getErrorMessage(err, "加载供应商失败");
  } finally {
    loading.value = false;
  }
}

async function saveProfile() {
  saving.value = true;
  error.value = "";
  try {
    party.value = await updateBrandParty(partyId(), {
      name: form.value.name.trim(),
      region: form.value.region.trim() || null,
      contact_name: form.value.contactName.trim(),
      contact_phone: form.value.contactPhone.trim(),
      description: form.value.description.trim() || null,
      supplier_category: form.value.supplierCategory,
      stock_status: form.value.stockStatus,
      is_annual_standard: form.value.annualStandard,
    });
    editing.value = false;
    if (party.value && route.query.category !== party.value.supplier_category) {
      await router.replace({ query: { ...route.query, category: party.value.supplier_category } });
    }
  } catch (err) {
    error.value = getErrorMessage(err, "保存失败");
  } finally {
    saving.value = false;
  }
}

async function toggleParty() {
  if (!party.value) return;
  error.value = "";
  try {
    party.value = await setBrandPartyStatus(
      party.value.id,
      party.value.status === "active" ? "disabled" : "active",
    );
  } catch (err) {
    error.value = getErrorMessage(err, "更新状态失败");
  }
}

function openAccount() {
  accountForm.value = { displayName: "", account: "", password: "" };
  accountError.value = "";
  accountDialog.value = true;
}

async function submitAccount() {
  accountError.value = "";
  if (!accountForm.value.displayName.trim() || !accountForm.value.account.trim()) {
    accountError.value = "请填写登录人姓名和登录账号";
    return;
  }
  accountSubmitting.value = true;
  try {
    const created = await addBrandPartyAccount(partyId(), {
      display_name: accountForm.value.displayName.trim(),
      account: accountForm.value.account.trim(),
      password: accountForm.value.password.trim() || null,
    });
    accountDialog.value = false;
    notice.value = `登录账号已添加。账号 ${created.account}，初始密码 ${created.initial_password}`;
    await load();
  } catch (err) {
    accountError.value = getErrorMessage(err, "添加账号失败");
  } finally {
    accountSubmitting.value = false;
  }
}

async function toggleAccount(accountId: string, status: string) {
  error.value = "";
  try {
    await setBrandPartyAccountStatus(partyId(), accountId, status === "active" ? "disabled" : "active");
    await load();
  } catch (err) {
    error.value = getErrorMessage(err, "更新账号失败");
  }
}

async function resetPassword(accountId: string) {
  error.value = "";
  try {
    const result = await resetBrandPartyPassword(partyId(), accountId);
    notice.value = `密码已重置。新密码 ${result.initial_password}`;
  } catch (err) {
    error.value = getErrorMessage(err, "重置密码失败");
  }
}

watch(() => route.params.id, () => {
  void load();
}, { immediate: true });
</script>

<template>
  <div v-loading="loading" class="ops-page">
    <el-alert v-if="error" :title="error" type="error" show-icon @close="error = ''" />
    <el-alert v-if="notice" :title="notice" type="success" show-icon @close="notice = ''" />

    <section v-if="party" class="content-panel">
      <div class="detail-head">
        <div class="title-row">
          <h2>{{ party.name }}</h2>
          <el-tag :type="party.status === 'active' ? 'success' : 'info'" size="small" disable-transitions>
            {{ party.status === "active" ? "启用" : "停用" }}
          </el-tag>
        </div>
        <div class="head-actions">
          <el-button @click="editing = !editing">{{ editing ? "取消编辑" : "编辑资料" }}</el-button>
          <el-button :type="party.status === 'active' ? 'danger' : 'primary'" plain @click="toggleParty">
            {{ party.status === "active" ? "停用" : "启用" }}
          </el-button>
        </div>
      </div>

      <el-form v-if="editing" label-position="top" class="profile-form" @submit.prevent="saveProfile">
        <div class="form-grid">
          <el-form-item label="供应商名称" required>
            <el-input v-model="form.name" maxlength="128" />
          </el-form-item>
          <el-form-item label="所在地区（选填）">
            <el-input v-model="form.region" maxlength="128" placeholder="如：广东佛山" />
          </el-form-item>
          <el-form-item label="联系人" required>
            <el-input v-model="form.contactName" maxlength="64" />
          </el-form-item>
          <el-form-item label="联系电话" required>
            <el-input v-model="form.contactPhone" maxlength="11" placeholder="11 位手机号" />
          </el-form-item>
          <el-form-item label="供应商分类" required>
            <el-select v-model="form.supplierCategory">
              <el-option label="产品供应商" value="product" />
              <el-option label="设计供应商" value="design" />
            </el-select>
          </el-form-item>
          <el-form-item label="在库情况">
            <el-select v-model="form.stockStatus">
              <el-option label="在库" value="in_stock" />
              <el-option label="未入库" value="not_in_stock" />
            </el-select>
          </el-form-item>
          <el-form-item label="年度标单位">
            <el-switch v-model="form.annualStandard" active-text="是" inactive-text="否" />
          </el-form-item>
          <el-form-item label="说明（选填）" class="span-2">
            <el-input v-model="form.description" type="textarea" :rows="2" />
          </el-form-item>
        </div>
        <el-button type="primary" :loading="saving" @click="saveProfile">保存</el-button>
      </el-form>
      <dl v-else class="summary-grid">
        <div>
          <dt>联系人</dt>
          <dd>{{ party.contact_name || "—" }}</dd>
        </div>
        <div>
          <dt>联系电话</dt>
          <dd>{{ party.contact_phone || "—" }}</dd>
        </div>
        <div>
          <dt>所在地区</dt>
          <dd>{{ party.region || "—" }}</dd>
        </div>
        <div>
          <dt>登录账号</dt>
          <dd>{{ party.primary_account || "—" }}</dd>
        </div>
        <div>
          <dt>供应商分类</dt>
          <dd>{{ supplierCategoryLabel[party.supplier_category] }}</dd>
        </div>
        <div>
          <dt>在库情况</dt>
          <dd>{{ party.stock_status === "in_stock" ? "在库" : "未入库" }}</dd>
        </div>
        <div>
          <dt>年度标单位</dt>
          <dd>{{ party.is_annual_standard ? "是" : "否" }}</dd>
        </div>
        <div class="span-2">
          <dt>说明</dt>
          <dd>{{ party.description || "—" }}</dd>
        </div>
      </dl>
    </section>

    <section v-if="party" class="content-panel">
      <el-tabs v-model="activeTab">
        <el-tab-pane name="accounts">
          <template #label>
            登录账号
            <span class="tab-count">{{ party.accounts.length }}</span>
          </template>
          <div class="tab-toolbar">
            <p class="hint">每家供应商只有创建时的第一个账号是管理员，之后添加的都是员工。只有管理员能管理内部账号。</p>
            <el-button type="primary" data-action="add-account" @click="openAccount">添加账号</el-button>
          </div>
          <el-table :data="party.accounts" class="data-table" empty-text="暂无登录账号">
            <el-table-column label="姓名" min-width="160">
              <template #default="{ row }">
                {{ row.display_name }}
                <el-tag v-if="row.is_admin" size="small" disable-transitions>管理员</el-tag>
              </template>
            </el-table-column>
            <el-table-column label="登录账号" min-width="200" prop="account" />
            <el-table-column label="状态" width="100">
              <template #default="{ row }">
                <el-tag :type="row.status === 'active' ? 'success' : 'info'" size="small" disable-transitions>
                  {{ row.status === "active" ? "启用" : "停用" }}
                </el-tag>
              </template>
            </el-table-column>
            <el-table-column label="操作" width="180" fixed="right">
              <template #default="{ row }">
                <el-button link type="primary" size="small" @click="resetPassword(row.id)">重置密码</el-button>
                <el-button link :type="row.status === 'active' ? 'danger' : 'primary'" size="small" @click="toggleAccount(row.id, row.status)">
                  {{ row.status === "active" ? "停用" : "启用" }}
                </el-button>
              </template>
            </el-table-column>
          </el-table>
        </el-tab-pane>

        <el-tab-pane name="brands">
          <template #label>
            品牌
            <span class="tab-count">{{ brandTotal }}</span>
          </template>
          <el-table :data="pagedBrands" class="data-table" empty-text="暂无品牌" style="width: 100%">
            <el-table-column label="品牌编号" width="160">
              <template #default="{ row }">
                <span class="code-text">{{ row.code }}</span>
              </template>
            </el-table-column>
            <el-table-column label="品牌名称" min-width="160" prop="name" />
            <el-table-column label="国家/地区" min-width="120">
              <template #default="{ row }">{{ row.country || "—" }}</template>
            </el-table-column>
            <el-table-column label="产品数" width="100">
              <template #default="{ row }">{{ productCountByBrand.get(row.id) || 0 }}</template>
            </el-table-column>
            <el-table-column label="状态" width="100">
              <template #default="{ row }">
                <el-tag :type="row.status === 'active' ? 'success' : 'info'" size="small" disable-transitions>
                  {{ row.status === "active" ? "启用" : "停用" }}
                </el-tag>
              </template>
            </el-table-column>
          </el-table>
          <div v-if="brandTotal > 0" class="table-footer">
            <span class="footer-total">共 {{ brandTotal }} 个品牌</span>
            <el-pagination
              v-model:current-page="brandPage"
              v-model:page-size="brandPageSize"
              :total="brandTotal"
              :page-sizes="[10, 20, 50]"
              background
              layout="sizes, prev, pager, next"
              size="small"
            />
          </div>
        </el-tab-pane>

        <el-tab-pane name="products">
          <template #label>
            产品
            <span class="tab-count">{{ productTotal }}</span>
          </template>
          <el-table :data="pagedProducts" class="data-table" empty-text="暂无产品" style="width: 100%">
            <el-table-column label="产品编号" width="170">
              <template #default="{ row }">
                <span class="code-text">{{ row.code }}</span>
              </template>
            </el-table-column>
            <el-table-column label="产品名称" min-width="180" prop="name" />
            <el-table-column label="品牌" min-width="140">
              <template #default="{ row }">{{ brandLabel(row.brand_id) }}</template>
            </el-table-column>
            <el-table-column label="类目" min-width="180">
              <template #default="{ row }">{{ categoryLabel(row.category_id) }}</template>
            </el-table-column>
            <el-table-column label="价格" width="120">
              <template #default="{ row }">{{ row.price || "—" }}</template>
            </el-table-column>
            <el-table-column label="状态" width="100">
              <template #default="{ row }">
                <el-tag :type="row.status === 'active' ? 'success' : 'info'" size="small" disable-transitions>
                  {{ row.status === "active" ? "启用" : "已停用" }}
                </el-tag>
              </template>
            </el-table-column>
            <el-table-column label="操作" width="90" fixed="right">
              <template #default="{ row }">
                <el-button link type="primary" size="small" @click="router.push(`/supply/materials/products/${row.id}`)">
                  详情
                </el-button>
              </template>
            </el-table-column>
          </el-table>
          <div v-if="productTotal > 0" class="table-footer">
            <span class="footer-total">共 {{ productTotal }} 个产品</span>
            <el-pagination
              v-model:current-page="productPage"
              v-model:page-size="productPageSize"
              :total="productTotal"
              :page-sizes="[10, 20, 50]"
              background
              layout="sizes, prev, pager, next"
              size="small"
            />
          </div>
        </el-tab-pane>

        <el-tab-pane name="analysis">
          <template #label>智能分析</template>
          <el-alert v-if="analysisError" :title="analysisError" type="error" show-icon :closable="false" />
          <template v-else-if="analysis">
            <div class="metric-grid analysis-metrics">
              <div class="metric-card">
                <div class="metric-label">在库型号</div>
                <div class="metric-value">{{ analysis.product_count }}</div>
                <div class="metric-footer">启用 {{ analysis.active_product_count }}</div>
              </div>
              <div class="metric-card">
                <div class="metric-label">覆盖项目</div>
                <div class="metric-value">{{ analysis.project_count }}</div>
                <div class="metric-footer">已使用 {{ analysis.used_model_count }} 个型号</div>
              </div>
            </div>
            <p class="hint analysis-hint">
              {{ analysis.basis === "quantity" ? "使用占比按最新算量单中的数量计算。" : "还没有算量数量，使用占比按项目选用次数计算。" }}
            </p>
            <h3 class="analysis-title">型号使用占比</h3>
            <el-table :data="analysis.models" class="data-table" empty-text="暂无型号">
              <el-table-column label="型号" min-width="160" prop="name" />
              <el-table-column label="编号" width="140">
                <template #default="{ row }"><span class="code-text">{{ row.code }}</span></template>
              </el-table-column>
              <el-table-column label="品牌" min-width="120" prop="brand_name" />
              <el-table-column label="项目数" width="90" prop="project_count" />
              <el-table-column label="算量" width="100">
                <template #default="{ row }">{{ row.quantity || "—" }}</template>
              </el-table-column>
              <el-table-column label="使用占比" min-width="180">
                <template #default="{ row }">
                  <div class="share-cell">
                    <span class="share-bar"><span :style="{ width: `${row.share_percent}%` }" /></span>
                    <span>{{ row.share_percent }}%</span>
                  </div>
                </template>
              </el-table-column>
            </el-table>
            <h3 class="analysis-title">品牌使用占比</h3>
            <el-table :data="analysis.brands" class="data-table" empty-text="暂无品牌">
              <el-table-column label="品牌" min-width="160" prop="name" />
              <el-table-column label="型号数" width="90" prop="product_count" />
              <el-table-column label="项目数" width="90" prop="project_count" />
              <el-table-column label="使用占比" min-width="180">
                <template #default="{ row }">
                  <div class="share-cell">
                    <span class="share-bar"><span :style="{ width: `${row.share_percent}%` }" /></span>
                    <span>{{ row.share_percent }}%</span>
                  </div>
                </template>
              </el-table-column>
            </el-table>
          </template>
        </el-tab-pane>
      </el-tabs>
    </section>

    <el-dialog v-model="accountDialog" title="添加登录账号" width="480px">
      <el-alert v-if="accountError" :title="accountError" type="error" :closable="false" show-icon class="form-error" />
      <el-form label-position="top">
        <el-form-item label="登录人姓名" required>
          <el-input v-model="accountForm.displayName" maxlength="128" placeholder="在系统中显示的姓名" />
        </el-form-item>
        <el-form-item label="登录账号" required>
          <el-input v-model="accountForm.account" maxlength="255" placeholder="手机号或邮箱" data-field="login-account" />
          <div class="field-hint">手机号为 11 位，邮箱不区分大小写。</div>
        </el-form-item>
        <el-form-item label="初始密码（选填）">
          <el-input
            v-model="accountForm.password"
            type="password"
            show-password
            maxlength="128"
            autocomplete="new-password"
            placeholder="留空则自动生成"
          />
          <div class="field-hint">自行填写时至少 6 位。添加成功后只显示一次。</div>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="accountDialog = false">取消</el-button>
        <el-button type="primary" :loading="accountSubmitting" @click="submitAccount">添加</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.detail-head {
  display: flex;
  justify-content: space-between;
  gap: 16px;
  align-items: center;
  flex-wrap: wrap;
}

.title-row,
.head-actions {
  display: flex;
  align-items: center;
  gap: 8px;
}

.detail-head h2,
.detail-head h3 {
  margin: 0;
}

.summary-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 16px 24px;
  margin: 16px 0 0;
}

.summary-grid dt {
  margin: 0 0 4px;
  color: var(--color-text-muted);
  font-size: var(--font-size-caption);
}

.summary-grid dd {
  margin: 0;
  color: var(--color-text-primary);
  line-height: 1.5;
  word-break: break-all;
}

.summary-grid .span-2 {
  grid-column: 1 / -1;
}

.profile-form {
  margin-top: 16px;
}

.form-grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  column-gap: 16px;
}

.form-grid .span-2 {
  grid-column: 1 / -1;
}

.form-grid :deep(.el-form-item) {
  margin-bottom: 14px;
}

.tab-toolbar {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 16px;
  margin-bottom: 12px;
}

.hint,
.field-hint {
  color: var(--color-text-muted);
  font-size: var(--font-size-caption);
  line-height: 1.4;
}

.hint {
  margin: 0;
}

.field-hint {
  margin-top: 6px;
}

.form-error {
  margin-bottom: 14px;
}

.analysis-metrics {
  margin-top: 4px;
}

.analysis-hint {
  margin: 12px 0;
}

.analysis-title {
  margin: 16px 0 8px;
  font-size: 14px;
  font-weight: 600;
}

.share-cell {
  display: flex;
  align-items: center;
  gap: 8px;
}

.share-bar {
  flex: 1;
  height: 6px;
  border-radius: 99px;
  background: var(--color-border, #e5e7eb);
  overflow: hidden;
}

.share-bar span {
  display: block;
  height: 100%;
  background: var(--el-color-primary);
}

@media (max-width: 960px) {
  .summary-grid,
  .form-grid {
    grid-template-columns: 1fr;
  }
}
</style>
