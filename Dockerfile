# Imagen reproducible sdet-challenge: SUT + Playwright TS + Locust + harness/MCP.
FROM python:3.12-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PLAYWRIGHT_BROWSERS_PATH=/ms-playwright \
    DATABASE_PATH=/app/data/sdet_challenge.db \
    BASE_URL=http://127.0.0.1:8000 \
    TARGET_HOST=http://127.0.0.1:8000

WORKDIR /app

# Node.js 22 LTS (better-sqlite3 >=13 exige engines.node >=22) + toolchain nativo.
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        ca-certificates \
        curl \
        gnupg \
        build-essential \
        python3 \
    && curl -fsSL https://deb.nodesource.com/setup_22.x | bash - \
    && apt-get install -y --no-install-recommends nodejs \
    && rm -rf /var/lib/apt/lists/*

# Capas de dependencias Python (cache-friendly).
COPY pyproject.toml README.md ./
COPY app/ app/
COPY tests/ tests/
COPY performance/ performance/
COPY scripts/ scripts/
COPY mcp_server/ mcp_server/
COPY AGENTS.md AI_HARNESS.md MCP.md AUDIT.md ./
RUN pip install --upgrade pip \
    && pip install -e .

# Suite Playwright TypeScript + Chromium y libs del sistema.
COPY e2e/package.json e2e/package-lock.json e2e/
RUN cd e2e \
    && npm ci \
    && npx playwright install --with-deps chromium

COPY e2e/ e2e/
COPY reports/.gitkeep reports/.gitkeep

RUN mkdir -p /app/data /app/reports \
    && chmod 777 /app/data /app/reports

EXPOSE 8000

HEALTHCHECK --interval=5s --timeout=3s --start-period=10s --retries=12 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=2)"

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
