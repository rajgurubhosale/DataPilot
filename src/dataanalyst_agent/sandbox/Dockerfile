# syntax=docker/dockerfile:1
FROM python:3.12-slim AS builder

RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"

RUN --mount=type=cache,target=/root/.cache/pip \
    --mount=type=bind,source=requirements.sandbox.txt,target=/tmp/requirements.txt \
    pip install -r /tmp/requirements.txt \
    && pip uninstall -y pip setuptools \
    && find /opt/venv -type d -name "__pycache__" -exec rm -rf {} + \
    && find /opt/venv -type d -name "tests" -exec rm -rf {} +

FROM python:3.12-slim

RUN useradd -m -s /bin/bash sandbox
COPY --from=builder /opt/venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"

WORKDIR /sandbox
USER sandbox
CMD ["python"]
