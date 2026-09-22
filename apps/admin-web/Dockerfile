FROM node:20-alpine AS builder

WORKDIR /app

COPY apps/admin-web/package.json ./
RUN npm install

COPY apps/admin-web/ ./
RUN npm run build

FROM nginx:alpine
RUN rm -f /docker-entrypoint.d/10-listen-on-ipv6-by-default.sh
COPY --from=builder /app/dist /usr/share/nginx/html
COPY apps/admin-web/nginx.conf /etc/nginx/conf.d/default.conf
