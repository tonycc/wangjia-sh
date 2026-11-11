<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import { useRouter } from "vue-router";
import { getErrorMessage } from "../../api/client";
import {
  createBrandParty,
  listBrandParties,
  setBrandPartyStatus,
  supplierCategoryLabel,
  type BrandParty,
  type SupplierCategory,
} from "../../api/brandParty";
import { useLocalPagination } from "../../composables/useLocalPagination";

const router = useRouter();
const loading = ref(false);
const error = ref("");
const notice = ref("");
const keyword = ref("");
const statusFilter = ref("");
const categoryFilter = ref("");
const parties = ref<BrandParty[]>([]);
const { currentPage, pageSize, total, pagedItems } = useLocalPagination(computed(() => parties.value));

const dialogVisible = ref(false);
const submitting = ref(false);
const formError = ref("");
const form = ref({
  name: "",
  region: "",
  contactName: "",
  contactPhone: "",
  description: "",
  supplierCategory: "product" as SupplierCategory,
  stockStatus: "in_stock" as "in_stock" | "not_in_stock",
  annualStandard: false,
  accountName: "",
  account: "",
  password: "",
});

async function search() {
  loading.value = true;
  error.value = "";
  try {
    parties.value = await listBrandParties({
      keyword: keyword.value.trim(),
      status: statusFilter.value,
      supplier_category: categoryFilter.value,
    });
  } catch (err) {
    error.value = getErrorMessage(err, "加载供应商失败");
  } finally {
    loading.value = false;
  }
}

function openCreate() {
  form.value = {
    name: "",
    region: "",
    contactName: "",
    contactPhone: "",
    description: "",
    supplierCategory: "product",
    stockStatus: "in_stock",
    annualStandard: false,
    accountName: "",
    account: "",
    password: "",
  };
  formError.value = "";
  dialogVisible.value = true;
}

async function submitCreate() {
  formError.value = "";
  if (!form.value.name.trim() || !form.value.contactName.trim() || !form.value.contactPhone.trim()) {
    formError.value = "请填写供应商名称、联系人和联系电话";
    return;
  }
  if (!form.value.accountName.trim() || !form.value.account.trim()) {
    formError.value = "请填写登录人姓名和登录账号";
    return;
  }
  submitting.value = true;
  try {
    const created = await createBrandParty({
      name: form.value.name.trim(),
      region: form.value.region.trim() || null,
      contact_name: form.value.contactName.trim(),
      contact_phone: form.value.contactPhone.trim(),
      description: form.value.description.trim() || null,
      supplier_category: form.value.supplierCategory,
      stock_status: form.value.stockStatus,
      is_annual_standard: form.value.annualStandard,
      account_name: form.value.accountName.trim(),
      account: form.value.account.trim(),
      password: form.value.password.trim() || null,
    });
    dialogVisible.value = false;
    notice.value = `供应商已创建。登录账号 ${created.primary_account}，初始密码 ${created.initial_password}`;
    await search();
  } catch (err) {
    formError.value = getErrorMessage(err, "创建失败");
  } finally {
    submitting.value = false;
  }
}

function categoryText(category: string | null | undefined) {
  if (category === "product" || category === "design") return supplierCategoryLabel[category];
  return "—";
}

async function toggleStatus(row: BrandParty) {
  error.value = "";
  try {
    await setBrandPartyStatus(row.id, row.status === "active" ? "disabled" : "active");
    await search();
  } catch (err) {
    error.value = getErrorMessage(err, "更新状态失败");
  }
}

onMounted(search);
</script>

<template>
  <div class="ops-page">
    <el-alert v-if="error" :title="error" type="error" show-icon @close="error = ''" />
    <el-alert v-if="notice" :title="notice" type="success" show-icon @close="notice = ''" />

    <section class="content-panel filter-panel">
      <div class="filter-bar">
        <el-input
          v-model="keyword"
          clearable
          placeholder="搜索供应商、联系人或登录账号"
          style="width: 280px"
          data-field="keyword"
          @keyup.enter="search"
          @clear="search"
        />
        <el-select
          v-model="categoryFilter"
          clearable
          placeholder="供应商分类"
          style="width: 140px"
          data-field="category-filter"
          @change="search"
        >
          <el-option label="产品供应商" value="product" />
          <el-option label="设计供应商" value="design" />
        </el-select>
        <el-select v-model="statusFilter" clearable placeholder="状态" style="width: 120px" @change="search">
          <el-option label="启用" value="active" />
          <el-option label="停用" value="disabled" />
        </el-select>
        <el-button type="primary" class="create-button" data-action="create-party" @click="openCreate">
          新建供应商
        </el-button>
      </div>
    </section>

    <section class="content-panel">
      <el-table v-loading="loading" :data="pagedItems" class="data-table" empty-text="暂无供应商" style="width: 100%">
        <el-table-column label="供应商" min-width="180" prop="name" />
        <el-table-column label="供应商分类" width="120">
          <template #default="{ row }">
            {{ categoryText(row.supplier_category) }}
          </template>
        </el-table-column>
        <el-table-column label="在库情况" width="110">
          <template #default="{ row }">
            <el-tag :type="row.stock_status === 'in_stock' ? 'success' : 'info'" size="small" disable-transitions>
              {{ row.stock_status === "in_stock" ? "在库" : "未入库" }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="年度标单位" width="120">
          <template #default="{ row }">{{ row.is_annual_standard ? "是" : "否" }}</template>
        </el-table-column>
        <el-table-column label="联系人" min-width="180">
          <template #default="{ row }">
            <div class="stack-cell">
              <span>{{ row.contact_name || "—" }}</span>
              <span>{{ row.contact_phone || "—" }}</span>
            </div>
          </template>
        </el-table-column>
        <el-table-column label="登录账号" min-width="200">
          <template #default="{ row }">{{ row.primary_account || "—" }}</template>
        </el-table-column>
        <el-table-column label="状态" width="100">
          <template #default="{ row }">
            <el-tag :type="row.status === 'active' ? 'success' : 'info'" size="small" disable-transitions>
              {{ row.status === "active" ? "启用" : "停用" }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="150" fixed="right">
          <template #default="{ row }">
            <el-button link type="primary" size="small" @click="router.push(`/supply/brand-parties/${row.id}`)">
              详情
            </el-button>
            <el-button link :type="row.status === 'active' ? 'danger' : 'primary'" size="small" @click="toggleStatus(row)">
              {{ row.status === "active" ? "停用" : "启用" }}
            </el-button>
          </template>
        </el-table-column>
      </el-table>
      <div v-if="total > 0" class="table-footer">
        <span class="footer-total">共 {{ total }} 个供应商</span>
        <el-pagination
          v-model:current-page="currentPage"
          v-model:page-size="pageSize"
          :total="total"
          :page-sizes="[10, 20, 50]"
          background
          layout="sizes, prev, pager, next"
          size="small"
        />
      </div>
    </section>

    <!-- 880px：基本资料与登录账号各有一组并排字段，680px 时两列输入过窄 -->
    <el-dialog
      v-model="dialogVisible"
      title="新建供应商"
      width="880px"
      align-center
      class="brand-party-dialog"
    >
      <el-alert
        v-if="formError"
        :title="formError"
        type="error"
        :closable="false"
        show-icon
        class="form-error"
      />
      <el-form label-position="top" @submit.prevent="submitCreate">
        <section class="form-block">
          <header class="form-section">
            <h3>基本资料</h3>
            <p v-if="form.supplierCategory === 'design'">
              登录账号使用独立的设计供应商角色，权限不与产品供应商锁在一起。
            </p>
            <p v-else>供应商共用租户类目，创建后可维护自己的品牌和产品。</p>
          </header>
          <div class="form-grid">
            <el-form-item label="供应商分类" required>
              <el-select v-model="form.supplierCategory" data-field="supplier-category">
                <el-option label="产品供应商" value="product" />
                <el-option label="设计供应商" value="design" />
              </el-select>
            </el-form-item>
            <el-form-item label="供应商名称" required>
              <el-input
                v-model="form.name"
                maxlength="128"
                placeholder="如：东鹏控股"
                data-field="party-name"
              />
            </el-form-item>
            <el-form-item label="所在地区（选填）">
              <el-input v-model="form.region" maxlength="128" placeholder="如：广东佛山" />
            </el-form-item>
            <el-form-item label="联系人" required>
              <el-input v-model="form.contactName" maxlength="64" placeholder="联系人姓名" />
            </el-form-item>
            <el-form-item label="联系电话" required>
              <el-input v-model="form.contactPhone" maxlength="11" placeholder="11 位手机号" />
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
              <el-input
                v-model="form.description"
                type="textarea"
                :rows="2"
                placeholder="补充合作范围或备注"
              />
            </el-form-item>
          </div>
        </section>
        <section class="form-block">
          <header class="form-section">
            <h3>登录账号</h3>
            <p>首个账号创建后即可登录。密码留空时自动生成，只在创建成功后显示一次。</p>
          </header>
          <div class="form-grid">
            <el-form-item label="登录人姓名" required>
              <el-input v-model="form.accountName" maxlength="128" placeholder="在系统中显示的姓名" />
            </el-form-item>
            <el-form-item label="登录账号" required>
              <el-input
                v-model="form.account"
                maxlength="255"
                placeholder="手机号或邮箱"
                data-field="login-account"
              />
              <div class="field-hint">手机号为 11 位，邮箱不区分大小写。</div>
            </el-form-item>
            <el-form-item label="初始密码（选填）" class="span-2">
              <el-input
                v-model="form.password"
                type="password"
                show-password
                maxlength="128"
                autocomplete="new-password"
                placeholder="留空则自动生成"
              />
              <div class="field-hint">自行填写时至少 6 位。创建成功后请通过安全渠道告知对方。</div>
            </el-form-item>
          </div>
        </section>
      </el-form>
      <template #footer>
        <el-button @click="dialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="submitting" data-action="submit-party" @click="submitCreate">
          创建
        </el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.create-button {
  margin-left: auto;
}

.form-error {
  margin-bottom: 14px;
}

.form-block + .form-block {
  margin-top: 2px;
  padding-top: 14px;
  border-top: 1px solid var(--color-border);
}

.form-section {
  margin: 0 0 12px;
}

.form-section h3 {
  margin: 0;
  color: var(--color-text-heading);
  font-size: var(--font-size-title);
  font-weight: var(--font-weight-title);
  line-height: 1.4;
}

.form-section p {
  margin: 4px 0 0;
  color: var(--color-text-muted);
  font-size: var(--font-size-caption);
  line-height: 1.5;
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

.form-block:last-child .span-2:last-child {
  margin-bottom: 0;
}

.field-hint {
  margin-top: 6px;
  color: var(--color-text-muted);
  font-size: var(--font-size-caption);
  line-height: 1.4;
}
</style>

<style>
/* 弹窗内容被传送到 body，scoped 选择器匹配不到对话框根节点 */
.brand-party-dialog.el-dialog {
  display: flex;
  flex-direction: column;
  max-height: calc(100vh - 64px);
}

.brand-party-dialog .el-dialog__body {
  overflow: auto;
}
</style>
