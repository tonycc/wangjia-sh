FROM node:20-alpine AS builder

WORKDIR /app

# admin-web 依赖 workspace 包 @tonycc/plan-editor（构建期还需要 api-client 类型），
# 必须在仓库根目录按 workspaces 安装。
COPY package.json package-lock.json ./
COPY apps/admin-web/package.json ./apps/admin-web/
# 其他工作区只需要清单，让 npm ci 与 package-lock.json 一致。
COPY apps/plan-web/package.json ./apps/plan-web/
COPY packages/shared-contracts/package.json ./packages/shared-contracts/
# plan-editor 的 prepare/ensure-dist 需要源码与 api-client 类型，安装前一并拷入。
COPY packages/api-client ./packages/api-client
COPY packages/plan-editor ./packages/plan-editor
COPY packages/plan-editor-vue ./packages/plan-editor-vue

RUN npm ci

COPY apps/admin-web ./apps/admin-web
RUN npm --workspace apps/admin-web run build

FROM nginx:alpine
RUN rm -f /docker-entrypoint.d/10-listen-on-ipv6-by-default.sh
COPY --from=builder /app/apps/admin-web/dist /usr/share/nginx/html
COPY apps/admin-web/nginx.conf /etc/nginx/conf.d/default.conf
