FROM node:20-alpine AS builder

WORKDIR /app

COPY package.json package-lock.json ./
COPY apps/plan-web/package.json ./apps/plan-web/
# 其他工作区只需要清单，让 npm ci 与 package-lock.json 一致。
COPY apps/admin-web/package.json ./apps/admin-web/
COPY packages/shared-contracts/package.json ./packages/shared-contracts/
# plan-editor 的 prepare/ensure-dist 需要源码与 api-client 类型，安装前一并拷入。
COPY packages/api-client ./packages/api-client
COPY packages/plan-editor ./packages/plan-editor
COPY packages/plan-editor-vue ./packages/plan-editor-vue

RUN npm ci

COPY apps/plan-web ./apps/plan-web
RUN npm --workspace apps/plan-web run build

FROM nginx:alpine
RUN rm -f /docker-entrypoint.d/10-listen-on-ipv6-by-default.sh
COPY --from=builder /app/apps/plan-web/dist /usr/share/nginx/html
COPY apps/plan-web/nginx.conf /etc/nginx/conf.d/default.conf
