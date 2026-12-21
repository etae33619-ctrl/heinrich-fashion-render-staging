FROM node:24-bookworm-slim AS frontend
WORKDIR /build
COPY my-react-ts-app/package.json my-react-ts-app/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY my-react-ts-app/ ./
ENV VITE_API_BASE_URL=""
RUN npm run build

FROM python:3.12-slim AS web
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /srv/backend
COPY Heinrich_fashion_backend/pyproject.toml ./
COPY Heinrich_fashion_backend/app ./app
RUN python -m pip install --no-cache-dir .
COPY Heinrich_fashion_backend/alembic.ini ./
COPY Heinrich_fashion_backend/migrations ./migrations
COPY deploy ./deploy
COPY --from=frontend /build/dist /srv/frontend
RUN useradd --system --create-home appuser \
    && mkdir -p /srv/private-exports \
    && chown appuser:appuser /srv/private-exports
ENV HF_FRONTEND_DIST=/srv/frontend EXPORT_STORAGE_DIR=/srv/private-exports
USER appuser
EXPOSE 10000
CMD ["python", "-m", "deploy.render_start"]
