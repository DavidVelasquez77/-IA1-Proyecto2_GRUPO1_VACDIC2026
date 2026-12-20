# Servidor MCP de Medicina (PC1 · Python + SWI-Prolog 9+ / janus_swi).
# Construir desde la raíz del repositorio:
#   docker build -f servers/medicina/Dockerfile -t robotin-medicina .
FROM python:3.12-slim-trixie

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    MEDICINA_HOST=0.0.0.0 \
    MEDICINA_PORT=8001

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
        swi-prolog-nox \
        gcc \
        libc6-dev \
    && rm -rf /var/lib/apt/lists/*

COPY servers/medicina/requirements.txt /tmp/medicina-requirements.txt
RUN python -m pip install --no-cache-dir -r /tmp/medicina-requirements.txt \
    && rm -f /tmp/medicina-requirements.txt \
    && useradd --create-home --uid 10001 medicina

COPY servers/__init__.py /app/servers/__init__.py
COPY servers/medicina /app/servers/medicina

# Verifica en build que janus_swi enlaza correctamente con SWI-Prolog 9+
RUN python -c "import janus_swi; print('JANUS_BUILD_OK:', janus_swi.query_once('X is 1+1'))"

USER medicina
EXPOSE 8001

HEALTHCHECK --interval=10s --timeout=5s --retries=6 --start-period=10s \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8001/healthz', timeout=3)"]

CMD ["python", "-m", "servers.medicina"]
