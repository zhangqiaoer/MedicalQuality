ARG BASE_IMAGE=python:3.11-slim
FROM ${BASE_IMAGE}

WORKDIR /app

ARG PIP_INDEX_URL=https://pypi.tuna.tsinghua.edu.cn/simple
RUN pip install --no-cache-dir uv -i "${PIP_INDEX_URL}"

ENV UV_INDEX_URL=${PIP_INDEX_URL} \
    UV_HTTP_TIMEOUT=300 \
    UV_HTTP_RETRIES=10 \
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    PATH="/opt/venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONPATH=/app/src

# Only install locked runtime dependencies from pyproject.toml + uv.lock; application code is mounted at runtime.
COPY pyproject.toml uv.lock ./
RUN uv sync \
    --frozen \
    --no-dev \
    --no-install-project \
    --index-url "${PIP_INDEX_URL}" \
    && rm -f pyproject.toml uv.lock

RUN mkdir -p /app/data /app/logs /app/outputs

EXPOSE 8010 7865

CMD ["uvicorn", "clinical_qc.api:app", "--host", "0.0.0.0", "--port", "8010", "--workers", "1"]
