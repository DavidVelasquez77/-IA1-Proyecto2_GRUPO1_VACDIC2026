# Servidor MCP de Soporte al Cliente (PC1 · Go + RAG chromem-go + Ollama).
# Construir desde la raíz del repositorio:
#   docker build -f servers/soporte/Dockerfile -t robotin-soporte .
FROM golang:1.25-alpine AS builder
WORKDIR /src

COPY servers/soporte/go.mod servers/soporte/go.sum ./
RUN go mod download

COPY servers/soporte/ ./
RUN CGO_ENABLED=0 GOOS=linux go build -o /out/soporte-mcp ./cmd/soporte \
    && CGO_ENABLED=0 GOOS=linux go build -o /out/soporte-reindexar ./cmd/reindexar \
    && CGO_ENABLED=0 GOOS=linux go build -o /out/soporte-token-prueba ./cmd/token_prueba

FROM alpine:3.20
RUN apk add --no-cache ca-certificates \
    && adduser -D -H -u 10001 robotin \
    && mkdir -p /app/testdata /var/lib/soporte/index \
    && chown -R robotin:robotin /app /var/lib/soporte

COPY --from=builder /out/soporte-mcp /usr/local/bin/soporte-mcp
COPY --from=builder /out/soporte-reindexar /usr/local/bin/soporte-reindexar
COPY --from=builder /out/soporte-token-prueba /usr/local/bin/soporte-token-prueba
COPY --chown=robotin:robotin servers/soporte/testdata /app/testdata

ENV SOPORTE_HOST=0.0.0.0 \
    SOPORTE_PORT=8002 \
    SOPORTE_DOCS_DIR=/app/testdata \
    SOPORTE_ALLOWED_ROOT=/app/testdata \
    SOPORTE_INDEX_DIR=/var/lib/soporte/index

USER robotin
WORKDIR /app
EXPOSE 8002

HEALTHCHECK --interval=10s --timeout=5s --retries=6 --start-period=10s \
    CMD ["wget", "-qO-", "http://127.0.0.1:8002/healthz"]

ENTRYPOINT ["/usr/local/bin/soporte-mcp"]
