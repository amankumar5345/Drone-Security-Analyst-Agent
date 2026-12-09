# Single free Render web service: builds the dashboard, then serves it + the API from FastAPI.
FROM node:22-slim AS web
WORKDIR /web
COPY web/package*.json ./
RUN npm ci
COPY web/ ./
RUN npm run build

FROM python:3.11-slim
WORKDIR /app
ENV PYTHONUNBUFFERED=1 DB_LIVE_PATH=/tmp/vigil-live.sqlite
COPY requirements-api.txt .
RUN pip install --no-cache-dir -r requirements-api.txt
COPY agent agent
COPY api api
COPY config config
COPY db db
COPY cache cache
COPY scenarios scenarios
COPY --from=web /web/dist web/dist
CMD uvicorn api.main:app --host 0.0.0.0 --port ${PORT:-8000}
