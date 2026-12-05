FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PYTHONPATH=/app

WORKDIR /app

# Зависимости ставятся отдельным слоем, чтобы правка кода не пересобирала их.
ARG INSTALL_DEV=false
COPY pyproject.toml ./
COPY scripts/requirements_from_pyproject.py /tmp/
RUN python /tmp/requirements_from_pyproject.py > /tmp/requirements.txt \
    && pip install -r /tmp/requirements.txt

COPY alembic.ini ./
COPY migrations ./migrations
COPY portal ./portal
COPY data ./data
COPY tests ./tests

RUN useradd --create-home --uid 1000 portal \
    && mkdir -p /data/uploads \
    && chown -R portal:portal /data
USER portal

EXPOSE 8000
CMD ["uvicorn", "portal.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--forwarded-allow-ips", "*"]
