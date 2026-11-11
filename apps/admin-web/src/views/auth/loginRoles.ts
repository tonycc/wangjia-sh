export interface LoginRole {
  code: "platform-admin" | "tenant-admin" | "project-ops" | "brand-party";
  name: string;
  description: string;
  path: string;
  clientId: "platform-admin-web" | "supply-web";
}

export const loginRoles: LoginRole[] = [
  {
    code: "platform-admin",
    name: "平台管理员",
    description: "管理租户、统一身份和平台配置",
    path: "/login/platform",
    clientId: "platform-admin-web",
  },
  {
    code: "tenant-admin",
    name: "企业管理员",
    description: "管理本企业的成员、角色和基础信息",
    path: "/login/tenant-admin",
    clientId: "supply-web",
  },
  {
    code: "project-ops",
    name: "项目运营",
    description: "按所属公司处理项目和算量",
    path: "/login/project-ops",
    clientId: "supply-web",
  },
  {
    code: "brand-party",
    name: "供应商",
    description: "产品供应商和设计供应商从这里登录",
    path: "/login/brand-party",
    clientId: "supply-web",
  },
];

export const visibleLoginRoles = loginRoles.filter((role) => role.code !== "platform-admin");

export function isCompatibleRedirect(path: string, clientId: LoginRole["clientId"]): boolean {
  if (!path.startsWith("/") || path.startsWith("//") || path.startsWith("/login")) return false;
  if (clientId === "platform-admin-web") return path.startsWith("/platform");
  return !path.startsWith("/platform");
}
