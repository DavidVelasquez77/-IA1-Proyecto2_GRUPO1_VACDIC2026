# Servidor MCP de Citas (PC3). Construir desde la raíz del repositorio:
#   docker build -f servers/citas/Dockerfile -t robotin-citas .
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 CITAS_HOST=0.0.0.0 CITAS_PORT=8005
WORKDIR /app

COPY servers/citas/requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt && useradd --create-home --uid 10001 citas

COPY servers/__init__.py servers/__init__.py
COPY servers/citas servers/citas

USER citas
EXPOSE 8005
CMD ["python", "-m", "servers.citas"]
