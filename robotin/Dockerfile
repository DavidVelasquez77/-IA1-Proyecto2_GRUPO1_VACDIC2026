FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app
COPY requirements-robotin.lock.txt /app/requirements-robotin.lock.txt
RUN python -m pip install --no-cache-dir -r /app/requirements-robotin.lock.txt

COPY contracts /app/contracts
COPY tests/fixtures/mcp /app/tests/fixtures/mcp
COPY robotin /app/robotin

EXPOSE 8501
CMD ["python", "-m", "streamlit", "run", "robotin/app.py", "--server.address=0.0.0.0", "--server.port=8501", "--browser.gatherUsageStats=false"]
