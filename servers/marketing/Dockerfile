# Debian slim (glibc) requerido por los binarios nativos de onnxruntime-node.
FROM node:22-bookworm-slim AS builder
WORKDIR /app

COPY servers/marketing/package.json servers/marketing/package-lock.json ./
RUN npm ci --no-audit --no-fund

COPY servers/marketing/tsconfig.json ./
COPY servers/marketing/src ./src
RUN npm run build

FROM node:22-bookworm-slim
WORKDIR /app
ENV NODE_ENV=production

COPY servers/marketing/package.json servers/marketing/package-lock.json ./
RUN npm ci --omit=dev --no-audit --no-fund

COPY --from=builder /app/dist ./dist
COPY servers/marketing/fixtures/models ./fixtures/models

RUN useradd -m -u 10001 robotin && chown -R robotin:robotin /app
USER robotin

EXPOSE 8003
CMD ["node", "dist/index.js"]
