FROM golang:1.25-alpine AS builder
WORKDIR /src

COPY servers/basedatos/go.mod servers/basedatos/go.sum ./
RUN go mod download

COPY servers/basedatos/ ./
RUN CGO_ENABLED=0 GOOS=linux go build -o /out/basedatos-mcp ./cmd/basedatos

FROM alpine:3.20
RUN apk add --no-cache ca-certificates && adduser -D -H -u 10001 robotin
USER robotin
COPY --from=builder /out/basedatos-mcp /usr/local/bin/basedatos-mcp

EXPOSE 8004
ENTRYPOINT ["/usr/local/bin/basedatos-mcp"]
