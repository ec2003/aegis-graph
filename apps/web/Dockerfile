# syntax=docker/dockerfile:1.7
# Static React 19 + TypeScript + Vite SPA built into immutable assets served by non-root Nginx.
# Zero Node.js server runtime in the production container (ADR-0014).

FROM node:22-alpine AS builder

WORKDIR /web

RUN corepack enable

COPY package.json pnpm-lock.yaml pnpm-workspace.yaml tsconfig.json node-env.d.ts vite.config.ts index.html ./
COPY src ./src

RUN pnpm install --frozen-lockfile && pnpm run build

FROM nginxinc/nginx-unprivileged:1.27-alpine AS runtime

COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=builder /web/dist /usr/share/nginx/html

USER 101:101

EXPOSE 8080
