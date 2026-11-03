<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import { useRouter } from "vue-router";
import { getErrorMessage } from "../../api/client";
import {
  createBrandParty,
  listBrandParties,
  setBrandPartyStatus,
  type BrandParty,
} from "../../api/brandParty";
import { useLocalPagination } from "../../composables/useLocalPagination";

const router = useRouter();
const loading = ref(false);
const error = ref("");
const notice = ref("");
const keyword = ref("");
const statusFilter = ref("");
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
    });
  } catch (err) {
    error.value = getErrorMessage(err, "加载品牌方失败");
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
    formError.value = "请填写品牌方名称、联系人和联系电话";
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
      account_name: form.value.accountName.trim(),
      account: form.value.account.trim(),
      password: form.value.password.trim() || null,
    });
    dialogVisible.value = false;
    notice.value = `品牌方已创建。登录账号 ${created.primary_account}，初始密码 ${created.initial_password}`;
    await search();
  } catch (err) {
    formError.value = getErrorMessage(err, "创建失败");
  } finally {
    submitting.value = false;
  }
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
          placeholder="搜索品牌方、联系人或登录账号"
          style="width: 280px"
          data-field="keyword"
          @keyup.enter="search"
          @clear="search"
        />
        <el-select v-model="statusFilter" clearable placeholder="状态" style="width: 120px" @change="search">
          <el-option label="启用" value="active" />
          <el-option label="停用" value="disabled" />
        </el-select>
        <el-button type="primary" class="create-button" data-action="create-party" @click="openCreate">
          新建品牌方
        </el-button>
      </div>
    </section>

    <section class="content-panel">
      <el-table v-loading="loading" :data="pagedItems" class="data-table" empty-text="暂无品牌方">
        <el-table-column label="品牌方" min-width="180" prop="name" />
        <el-table-column label="联系人" min-width="180">
          <template #default="{ row }">
            {{ row.contact_name || "—" }}<template v-if="row.contact_phone"> · {{ row.contact_phone }}</template>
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
            <el-button link type="primary" size="small" @click="router.push(`/supply/materials/brand-parties/${row.id}`)">
              详情
            </el-button>
            <el-button link :type="row.status === 'active' ? 'danger' : 'primary'" size="small" @click="toggleStatus(row)">
              {{ row.status === "active" ? "停用" : "启用" }}
            </el-button>
          </template>
        </el-table-column>
      </el-table>
      <div class="table-footer">共 {{ total }} 个品牌方</div>
      <el-pagination
        v-model:current-page="currentPage"
        v-model:page-size="pageSize"
        :total="total"
        layout="total, sizes, prev, pager, next"
        :page-sizes="[10, 20, 50]"
      />
    </section>

    <el-dialog v-model="dialogVisible" title="新建品牌方" width="640px">
      <el-alert v-if="formError" :title="formError" type="error" :closable="false" show-icon />
      <el-form label-position="top">
        <el-form-item label="品牌方名称" required>
          <el-input v-model="form.name" placeholder="如：东鹏控股" data-field="party-name" />
        </el-form-item>
        <el-form-item label="所在地区">
          <el-input v-model="form.region" placeholder="如：广东佛山" />
        </el-form-item>
        <el-form-item label="联系人" required>
          <el-input v-model="form.contactName" />
        </el-form-item>
        <el-form-item label="联系电话" required>
          <el-input v-model="form.contactPhone" maxlength="11" placeholder="11 位手机号" />
        </el-form-item>
        <el-form-item label="说明">
          <el-input v-model="form.description" type="textarea" />
        </el-form-item>
        <h3>登录账号</h3>
        <el-form-item label="登录人姓名" required>
          <el-input v-model="form.accountName" />
        </el-form-item>
        <el-form-item label="登录账号" required>
          <el-input v-model="form.account" placeholder="手机号或邮箱" data-field="login-account" />
        </el-form-item>
        <el-form-item label="初始密码">
          <el-input v-model="form.password" placeholder="留空则自动生成" />
        </el-form-item>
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
