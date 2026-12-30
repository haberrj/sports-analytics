FROM python:3.12-slim AS runtime

WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 UV_NO_SYNC=1 PATH="/app/.venv/bin:$PATH"

RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 \
    && rm -rf /var/lib/apt/lists/* && pip install --no-cache-dir uv==0.13.15 \
    && useradd --create-home app && mkdir -p /app/data && chown app /app/data

COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev
COPY src ./src
COPY scripts/database_tls.py ./scripts/
RUN DJANGO_SECRET_KEY=build-only python src/manage.py collectstatic --noinput

USER app
EXPOSE 8000
CMD ["gunicorn", "--no-control-socket", "--chdir", "src", "config.wsgi:application", "--bind", "0.0.0.0:8000", "--workers", "2", "--error-logfile", "-"]

FROM runtime AS development
USER root
RUN uv sync --frozen
USER app

FROM runtime AS production
