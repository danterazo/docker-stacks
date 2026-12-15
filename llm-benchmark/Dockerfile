# syntax=docker/dockerfile:1
FROM python:3.12-slim AS base
ARG UV_VERSION=0.13.15
ARG PROJECT
ENV UV_LINK_MODE=copy \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates git && rm -rf /var/lib/apt/lists/*
COPY .tools/uv /usr/local/bin/uv
WORKDIR /opt/project
COPY ${PROJECT}/pyproject.toml ${PROJECT}/uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project && rm -rf /root/.cache/uv
ENV PATH="/opt/project/.venv/bin:$PATH"
VOLUME ["/results"]
CMD ["/bin/sh"]
