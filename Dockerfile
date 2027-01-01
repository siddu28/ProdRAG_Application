FROM python:3.12-slim-bookworm AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 HOME=/tmp
RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 && rm -rf /var/lib/apt/lists/*
WORKDIR /app

FROM base AS dependencies
COPY requirements-local.txt .
RUN --mount=type=cache,target=/root/.cache/pip python -m venv /opt/venv && \
    sed '/^streamlit/d' requirements-local.txt > /tmp/api.txt && \
    /opt/venv/bin/pip install --prefer-binary -r /tmp/api.txt && /opt/venv/bin/pip check

FROM base AS api
COPY --from=dependencies /opt/venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"
RUN mkdir -p storage/processed storage/raw && chown -R 10001:10001 storage
# Match the client tested locally with the 1.15 Qdrant server.
RUN pip install --no-cache-dir --no-compile qdrant-client==1.16.2 && pip check
COPY app/ app/
USER 10001:10001
EXPOSE 8000
CMD ["uvicorn","app.main:app","--host","0.0.0.0","--port","8000","--workers","1","--no-access-log"]
