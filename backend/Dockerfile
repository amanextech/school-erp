# VEENAKSHARA Backend — Production/Staging Image (UAT-003B-002)
# Build from backend/ with a CI-generated release-identity.json in the build context:
#   python infrastructure/generate-release-identity.py --output backend/release-identity.json --require-clean
#   docker build -t veenakshara-backend:<tag> backend/
#
# Security properties:
#   - Python 3.13 slim base, pinned dependencies from uv.lock (--frozen, --no-dev).
#   - Non-root runtime UID/GID 10001:10001 (maps to host UID 110000 on QuaterlyVM).
#   - Read-only application code and immutable /app/release-identity.json (root:root, 0444).
#   - No hardcoded secrets, no automatic startup migrations, strict staging defaults.

FROM python:3.13-slim AS builder

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/opt/venv

WORKDIR /build

RUN pip install --no-cache-dir uv==0.13.12

COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project --compile-bytecode


FROM python:3.13-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/opt/venv/bin:${PATH}" \
    PYTHONPATH="/app" \
    SCHOOL_ERP_ENV="staging" \
    SCHOOL_ERP_ENV_CLASS="staging" \
    SCHOOL_ERP_TIME_SOURCE="chrony" \
    SCHOOL_ERP_RATE_LIMITER_FACTORY="app.authn.valkey_limiter:create_valkey_rate_limiter_backend" \
    SCHOOL_ERP_RELEASE_IDENTITY_FILE="/app/release-identity.json"

WORKDIR /app

RUN groupadd --gid 10001 veenakshara \
    && useradd --uid 10001 --gid 10001 --no-create-home --shell /usr/sbin/nologin veenakshara

COPY --from=builder --chown=root:root /opt/venv /opt/venv
COPY --chown=root:root alembic.ini ./alembic.ini
COPY --chown=root:root app ./app
COPY --chown=root:root migrations ./migrations
COPY --chown=root:root release-identity.json /app/release-identity.json

RUN chmod 0444 /app/release-identity.json /app/alembic.ini \
    && find /app/app /app/migrations -type d -exec chmod 0555 {} + \
    && find /app/app /app/migrations -type f -exec chmod 0444 {} +

USER 10001:10001

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD ["python", "-c", "import json, sys, urllib.request; data = json.loads(urllib.request.urlopen('http://127.0.0.1:8000/api/v1/health', timeout=3).read()); sys.exit(0 if data.get('status') == 'ok' else 1)"]

# Migrations are NEVER run at container startup.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--no-server-header"]
