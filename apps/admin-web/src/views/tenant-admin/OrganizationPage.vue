<script setup lang="ts">
import { computed, onMounted, reactive, ref } from "vue";
import { useRouter } from "vue-router";
import { ElMessageBox } from "element-plus";
import { useIdentityStore } from "../../stores/identity";
import {
  createTenantUser,
  getErrorMessage,
  listTenantMembers,
  listTenantRoles,
  updateTenantMember,
  type MemberInfo,
  type RoleItem,
} from "../../api/client";
import {
  companyPayload,
  createOrganization,
  listOrganizations,
  updateOrganization,
  type OrganizationNode,
} from "../../api/organization";

const router = useRouter();
const identity = useIdentityStore();
const nodes = ref<OrganizationNode[]>([]);
const members = ref<MemberInfo[]>([]);
const roles = ref<RoleItem[]>([]);
const selectedId = ref("");
const keyword = ref("");
const memberKeyword = ref("");
const includeChildren = ref(false);
const loading = ref(false);
const errorMsg = ref("");
const successMsg = ref("");

const orgDialogVisible = ref(false);
const orgSubmitting = ref(false);
const orgFormError = ref("");
const orgForm = reactive({
  mode: "create" as "create" | "rename",
  kind: "branch" as "branch" | "project",
  parentId: "",
  organizationId: "",
  name: "",
  remark: "",
});

const memberDialogVisible = ref(false);
const memberSubmitting = ref(false);
const memberFormError = ref("");
const editingMember = ref<MemberInfo | null>(null);
const memberForm = reactive({
  email: "",
  phone: "",
  displayName: "",
  password: "",
  roleIds: [] as string[],
  companyId: "",
});

const selected = computed(() => nodes.value.find((node) => node.id === selectedId.value) || null);
const projectOpsRole = computed(() => roles.value.find((role) => role.code === "project-ops"));

function childrenOf(node: OrganizationNode): OrganizationNode[] {
  if (node.kind === "headquarters") return nodes.value.filter((item) => item.kind === "branch");
  return nodes.value.filter((item) => item.parent_id === node.id);
}

function matches(node: OrganizationNode, query: string): boolean {
  return !query || node.name.toLocaleLowerCase().includes(query);
}

const treeRows = computed(() => {
  const query = keyword.value.trim().toLocaleLowerCase();
  const rows: { node: OrganizationNode; depth: number }[] = [];
  const roots = nodes.value.filter((node) => node.kind === "headquarters");
  const start = roots.length ? roots : nodes.value.filter((node) => node.kind === "branch");
  function shown(node: OrganizationNode): boolean {
    if (matches(node, query)) return true;
    return childrenOf(node).some((child) => shown(child));
  }
  function walk(node: OrganizationNode, depth: number, force: boolean) {
    const self = matches(node, query);
    if (query && !force && !shown(node)) return;
    rows.push({ node, depth });
    for (const child of childrenOf(node)) walk(child, depth + 1, force || self);
  }
  for (const node of start) walk(node, 0, false);
  return rows;
});

function orgIds(node: OrganizationNode, withChildren: boolean): string[] {
  if (!withChildren) return [node.id];
  return [node.id, ...childrenOf(node).flatMap((child) => orgIds(child, true))];
}

function memberRoleLabel(member: MemberInfo): string {
  const names = member.roles
    .map((code) => roles.value.find((role) => role.code === code)?.name || code)
    .filter(Boolean);
  return names.join("、") || "未分配角色";
}

function belongsToRoot(member: MemberInfo): boolean {
  if (member.organization_id) return false;
  return Boolean(member.headquarters) || member.roles.includes("tenant-admin");
}

function memberInNode(member: MemberInfo, node: OrganizationNode, withChildren: boolean): boolean {
  if (node.kind === "headquarters") {
    if (withChildren) return belongsToRoot(member) || Boolean(member.organization_id);
    return belongsToRoot(member);
  }
  const ids = new Set(orgIds(node, withChildren));
  return Boolean(member.organization_id && ids.has(member.organization_id));
}

const visibleMembers = computed(() => {
  const node = selected.value;
  if (!node) return [];
  const query = memberKeyword.value.trim().toLocaleLowerCase();
  return members.value.filter((member) => {
    if (!memberInNode(member, node, includeChildren.value)) return false;
    if (!query) return true;
    return [member.display_name, member.email, member.phone]
      .some((value) => value?.toLocaleLowerCase().includes(query));
  });
});

const directCount = computed(() => selected.value ? members.value.filter((member) => memberInNode(member, selected.value!, false)).length : 0);
const childCount = computed(() => selected.value ? childrenOf(selected.value).length : 0);
const descendantMemberCount = computed(() => {
  const node = selected.value;
  return node ? members.value.filter((member) => memberInNode(member, node, true)).length : 0;
});

function pathOf(node: OrganizationNode): string {
  const names = [node.name];
  let parentId = node.parent_id;
  while (parentId) {
    const parent = nodes.value.find((item) => item.id === parentId);
    if (!parent) break;
    names.unshift(parent.name);
    parentId = parent.parent_id;
  }
  const headquarters = nodes.value.find((item) => item.kind === "headquarters");
  if (headquarters && node.kind !== "headquarters" && names[0] !== headquarters.name) {
    names.unshift(headquarters.name);
  }
  return names.join(" / ");
}

function companyIdFor(node: OrganizationNode): string {
  return node.kind === "headquarters" ? "headquarters" : node.id;
}

async function load() {
  const tenantId = identity.tenantId;
  if (!tenantId) return;
  loading.value = true;
  errorMsg.value = "";
  try {
    const [tree, memberResponse, roleResponse] = await Promise.all([
      listOrganizations(tenantId),
      listTenantMembers(tenantId),
      listTenantRoles(tenantId),
    ]);
    nodes.value = tree.nodes;
    members.value = memberResponse.members;
    roles.value = roleResponse.roles;
    if (!nodes.value.some((node) => node.id === selectedId.value)) {
      selectedId.value = nodes.value.find((node) => node.kind === "headquarters")?.id || nodes.value[0]?.id || "";
    }
  } catch (error) {
    errorMsg.value = getErrorMessage(error, "组织架构加载失败");
  } finally {
    loading.value = false;
  }
}

function openCreateChild() {
  if (!selected.value) return;
  const headquarters = selected.value.kind === "headquarters";
  openCreate(headquarters ? "branch" : "project", headquarters ? "" : selected.value.id);
}

function openCreate(kind: "branch" | "project", parentId = "") {
  orgForm.mode = "create";
  orgForm.kind = kind;
  orgForm.parentId = parentId;
  orgForm.organizationId = "";
  orgForm.name = "";
  orgForm.remark = "";
  orgFormError.value = "";
  orgDialogVisible.value = true;
}

function openRename(node: OrganizationNode) {
  if (node.kind === "headquarters") {
    router.push("/supply/settings/profile");
    return;
  }
  orgForm.mode = "rename";
  orgForm.kind = node.kind === "project" ? "project" : "branch";
  orgForm.organizationId = node.id;
  orgForm.name = node.name;
  orgForm.remark = node.remark || "";
  orgFormError.value = "";
  orgDialogVisible.value = true;
}

async function submitOrg() {
  const tenantId = identity.tenantId;
  if (!tenantId || orgSubmitting.value) return;
  if (!orgForm.name.trim()) {
    orgFormError.value = "请填写公司名称";
    return;
  }
  orgSubmitting.value = true;
  orgFormError.value = "";
  try {
    if (orgForm.mode === "create") {
      const created = await createOrganization(tenantId, {
        kind: orgForm.kind,
        name: orgForm.name.trim(),
        parent_id: orgForm.parentId || null,
        remark: orgForm.remark.trim() || null,
      });
      selectedId.value = created.id;
      successMsg.value = `已新建下级公司「${created.name}」`;
    } else {
      await updateOrganization(tenantId, orgForm.organizationId, {
        name: orgForm.name.trim(),
        remark: orgForm.remark.trim() || null,
      });
      successMsg.value = "公司名称已更新";
    }
    orgDialogVisible.value = false;
    await load();
  } catch (error) {
    orgFormError.value = getErrorMessage(error, "保存失败");
  } finally {
    orgSubmitting.value = false;
  }
}

async function toggleStatus(node: OrganizationNode) {
  const tenantId = identity.tenantId;
  if (!tenantId || node.kind === "headquarters") return;
  const next = node.status === "active" ? "disabled" : "active";
  const verb = next === "disabled" ? "停用" : "启用";
  try {
    await ElMessageBox.confirm(`确认${verb}「${node.name}」？`, `${verb}公司`, {
      confirmButtonText: verb,
      cancelButtonText: "取消",
      type: "warning",
    });
  } catch {
    return;
  }
  try {
    await updateOrganization(tenantId, node.id, { status: next });
    successMsg.value = `已${verb}「${node.name}」`;
    await load();
  } catch (error) {
    errorMsg.value = getErrorMessage(error, `${verb}失败`);
  }
}

function resetMemberForm(companyId: string) {
  editingMember.value = null;
  memberForm.email = "";
  memberForm.phone = "";
  memberForm.displayName = "";
  memberForm.password = "";
  memberForm.roleIds = projectOpsRole.value ? [projectOpsRole.value.id] : [];
  memberForm.companyId = companyId;
  memberFormError.value = "";
}

function openAddMember() {
  if (!selected.value) return;
  resetMemberForm(companyIdFor(selected.value));
  memberDialogVisible.value = true;
}

function openEditMember(member: MemberInfo) {
  editingMember.value = member;
  memberForm.email = member.email || "";
  memberForm.phone = member.phone || "";
  memberForm.displayName = member.display_name || "";
  memberForm.password = "";
  memberForm.roleIds = roles.value.filter((role) => member.roles.includes(role.code)).map((role) => role.id);
  memberForm.companyId = member.headquarters ? "headquarters" : member.organization_id || "";
  memberFormError.value = "";
  memberDialogVisible.value = true;
}

const memberNeedsCompany = computed(() =>
  roles.value.some((role) => memberForm.roleIds.includes(role.id) && role.code === "project-ops"),
);

async function submitMember() {
  const tenantId = identity.tenantId;
  if (!tenantId || memberSubmitting.value) return;
  const email = memberForm.email.trim();
  const phone = memberForm.phone.trim();
  if (!email && !phone) {
    memberFormError.value = "邮箱和手机号至少填写一项";
    return;
  }
  if (email && !/^\S+@\S+\.\S+$/.test(email)) {
    memberFormError.value = "请输入有效的邮箱地址";
    return;
  }
  if (phone && !/^1[3-9]\d{9}$/.test(phone)) {
    memberFormError.value = "请输入有效的 11 位手机号";
    return;
  }
  if (memberNeedsCompany.value && !memberForm.companyId) {
    memberFormError.value = "项目运营必须选择所属公司";
    return;
  }
  if (!editingMember.value && memberForm.password.length < 8) {
    memberFormError.value = "初始密码至少需要 8 个字符";
    return;
  }
  const company = memberNeedsCompany.value
    ? companyPayload(memberForm.companyId)
    : { headquarters: false, organization_id: null };
  memberSubmitting.value = true;
  memberFormError.value = "";
  try {
    if (editingMember.value) {
      await updateTenantMember(tenantId, editingMember.value.identity_user_id, {
        email: email || null,
        phone: phone || null,
        display_name: memberForm.displayName.trim() || null,
        role_ids: memberForm.roleIds,
        ...company,
      });
      successMsg.value = "成员信息已更新";
    } else {
      await createTenantUser(tenantId, {
        email: email || null,
        phone: phone || null,
        display_name: memberForm.displayName.trim() || null,
        password: memberForm.password,
        role_ids: memberForm.roleIds,
        ...company,
      });
      successMsg.value = "已添加成员";
    }
    memberDialogVisible.value = false;
    await load();
  } catch (error) {
    memberFormError.value = getErrorMessage(error, "保存成员失败");
  } finally {
    memberSubmitting.value = false;
  }
}

function avatarText(member: MemberInfo): string {
  return (member.display_name || member.email || member.phone || "用").slice(0, 1);
}

function isCurrentLevel(member: MemberInfo): boolean {
  const node = selected.value;
  if (!node) return false;
  return node.kind === "headquarters" ? belongsToRoot(member) : member.organization_id === node.id;
}

onMounted(load);
</script>

<template>
  <div class="ops-page">
    <el-alert v-if="errorMsg" :title="errorMsg" type="error" show-icon @close="errorMsg = ''" />
    <el-alert v-if="successMsg" :title="successMsg" type="success" show-icon @close="successMsg = ''" />
    <div class="org-split" v-loading="loading">
      <section class="content-panel org-side">
        <div class="org-side-head">
          <strong>组织</strong>
          <span>{{ nodes.length }} 个</span>
        </div>
        <el-input v-model="keyword" clearable placeholder="搜索组织" />
        <ul class="org-tree">
          <li v-for="row in treeRows" :key="row.node.id">
            <button
              type="button"
              class="tree-row"
              :class="{ selected: row.node.id === selectedId, disabled: row.node.status !== 'active' }"
              :style="{ paddingLeft: `${12 + row.depth * 16}px` }"
              @click="selectedId = row.node.id"
            >
              <span class="caret">{{ childrenOf(row.node).length ? "▼" : "" }}</span>
              <span class="tree-name">{{ row.node.name }}</span>
              <span class="tree-count">{{ row.node.direct_member_count }}</span>
            </button>
          </li>
        </ul>
      </section>

      <section v-if="selected" class="content-panel org-detail">
        <div class="crumb">{{ pathOf(selected) }}</div>
        <div class="title-row">
          <div>
            <h2>{{ selected.name }}</h2>
            <p>直属成员 {{ directCount }} 人 · 含下级 {{ descendantMemberCount }} 人 · 下级组织 {{ childCount }} 个</p>
          </div>
          <div class="actions">
            <el-button type="primary" @click="openCreateChild">新建下级公司</el-button>
            <el-button @click="openRename(selected)">改名</el-button>
            <el-button
              v-if="selected.kind !== 'headquarters'"
              :type="selected.status === 'active' ? 'danger' : 'primary'"
              plain
              @click="toggleStatus(selected)"
            >
              {{ selected.status === "active" ? "停用" : "启用" }}
            </el-button>
          </div>
        </div>
        <div class="member-tab">成员 ({{ visibleMembers.length }})</div>
        <div class="member-toolbar">
          <el-input v-model="memberKeyword" clearable placeholder="搜索姓名或邮箱" style="width: 240px" />
          <label class="include-check">
            <el-checkbox v-model="includeChildren">包含下级组织成员</el-checkbox>
          </label>
          <span class="muted">{{ visibleMembers.length }} 名用户</span>
          <el-button type="primary" @click="openAddMember">添加成员</el-button>
        </div>
        <el-table :data="visibleMembers" class="data-table" empty-text="该组织下暂无用户">
          <el-table-column label="用户" min-width="180">
            <template #default="{ row }">
              <div class="user-cell">
                <span class="avatar">{{ avatarText(row) }}</span>
                <span>
                  {{ row.display_name || "未命名" }}
                  <small>{{ memberRoleLabel(row) }}</small>
                </span>
              </div>
            </template>
          </el-table-column>
          <el-table-column label="登录账号" min-width="200">
            <template #default="{ row }">{{ row.email || row.phone || "—" }}</template>
          </el-table-column>
          <el-table-column label="所属组织" min-width="180">
            <template #default="{ row }">
              {{ row.organization_name || (isCurrentLevel(row) && selected?.kind === "headquarters" ? selected.name : "—") }}<template v-if="isCurrentLevel(row)"> · 本级</template>
            </template>
          </el-table-column>
          <el-table-column label="操作" width="90">
            <template #default="{ row }">
              <el-button link type="primary" @click="openEditMember(row)">编辑</el-button>
            </template>
          </el-table-column>
        </el-table>
      </section>
    </div>

    <el-dialog v-model="orgDialogVisible" :title="orgForm.mode === 'create' ? '新建下级公司' : '改名'" width="480px">
      <el-alert v-if="orgFormError" :title="orgFormError" type="error" show-icon :closable="false" class="form-error" />
      <el-form label-position="top">
        <el-form-item label="公司名称" required>
          <el-input v-model="orgForm.name" maxlength="128" placeholder="请输入公司名称" />
        </el-form-item>
        <el-form-item label="备注">
          <el-input v-model="orgForm.remark" type="textarea" :rows="3" maxlength="2000" placeholder="请输入补充说明" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="orgDialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="orgSubmitting" @click="submitOrg">保存</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="memberDialogVisible" :title="editingMember ? '编辑成员' : '添加成员'" width="560px">
      <el-alert v-if="memberFormError" :title="memberFormError" type="error" show-icon :closable="false" class="form-error" />
      <el-form label-position="top">
        <el-form-item label="姓名">
          <el-input v-model="memberForm.displayName" maxlength="128" placeholder="请输入姓名" />
        </el-form-item>
        <div class="form-grid">
          <el-form-item label="邮箱">
            <el-input v-model="memberForm.email" placeholder="请输入邮箱" />
          </el-form-item>
          <el-form-item label="手机号">
            <el-input v-model="memberForm.phone" maxlength="11" placeholder="请输入 11 位手机号" />
          </el-form-item>
        </div>
        <el-form-item v-if="!editingMember" label="初始密码" required>
          <el-input v-model="memberForm.password" type="password" show-password placeholder="至少 8 个字符" />
        </el-form-item>
        <el-form-item label="角色">
          <el-checkbox-group v-model="memberForm.roleIds">
            <el-checkbox v-for="role in roles" :key="role.id" :value="role.id">{{ role.name }}</el-checkbox>
          </el-checkbox-group>
        </el-form-item>
        <el-form-item v-if="memberNeedsCompany" label="所属公司" required>
          <el-select v-model="memberForm.companyId" placeholder="请选择所属公司" style="width: 100%">
            <el-option
              v-for="node in nodes.filter((item) => item.status === 'active' || item.id === memberForm.companyId || (item.kind === 'headquarters' && memberForm.companyId === 'headquarters'))"
              :key="node.id"
              :label="node.name"
              :value="node.kind === 'headquarters' ? 'headquarters' : node.id"
            />
          </el-select>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="memberDialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="memberSubmitting" @click="submitMember">保存</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.org-split { display: grid; grid-template-columns: 280px minmax(0, 1fr); gap: 16px; align-items: start; }
.org-side-head, .title-row, .member-toolbar { display: flex; align-items: center; justify-content: space-between; gap: 12px; }
.org-side-head { margin-bottom: 12px; color: var(--color-text-muted); }
.org-tree { list-style: none; margin: 12px 0 0; padding: 0; }
.tree-row { display: flex; width: 100%; align-items: center; gap: 6px; border: 0; background: transparent; border-radius: 6px; padding: 8px 12px; cursor: pointer; text-align: left; }
.tree-row.selected { background: var(--color-primary-light); color: var(--color-primary); }
.tree-row.disabled .tree-name { color: var(--color-text-muted); }
.caret { width: 14px; color: var(--color-text-muted); font-size: 10px; }
.tree-name { min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.tree-count { margin-left: auto; color: var(--color-text-muted); }
.crumb, .title-row p, .user-cell small { color: var(--color-text-muted); font-size: 12px; }
.title-row { align-items: flex-start; margin-top: 6px; }
.title-row h2 { margin: 0; font-size: 20px; }
.title-row p { margin: 6px 0 0; }
.actions { display: flex; flex-wrap: wrap; justify-content: flex-end; gap: 8px; }
.member-tab { margin: 16px 0 12px; padding-bottom: 8px; border-bottom: 1px solid var(--color-border); color: var(--color-primary); font-weight: 600; }
.member-toolbar { margin-bottom: 12px; }
.include-check { display: flex; align-items: center; }
.user-cell { display: flex; align-items: center; gap: 8px; }
.user-cell small { display: block; }
.avatar { width: 32px; height: 32px; border-radius: 50%; display: flex; align-items: center; justify-content: center; background: var(--color-primary-light); color: var(--color-primary); font-weight: 600; }
.form-error { margin-bottom: 12px; }
.form-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 0 16px; }
</style>
