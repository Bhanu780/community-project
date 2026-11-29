# Saksham as one web service: FastAPI backend + built React web app + demo portal.
# Build:  docker build -t saksham .
# Run:    docker run -p 8000:8000 -e ANTHROPIC_API_KEY=... saksham   (key optional: offline mode without it)

# 1) build the web app
FROM node:22-slim AS web
WORKDIR /app/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

# 2) runtime
FROM python:3.12-slim
# Node lets yt-dlp solve YouTube's download checks (without it downloads fail with HTTP 403)
RUN apt-get update && apt-get install -y --no-install-recommends libstdc++6 ca-certificates \
    && rm -rf /var/lib/apt/lists/*
COPY --from=web /usr/local/bin/node /usr/local/bin/node
RUN node --version

ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    SAKSHAM_DATA_DIR=/data
WORKDIR /app
COPY backend/requirements.txt backend/requirements.txt
RUN pip install -r backend/requirements.txt

COPY backend/ backend/
COPY demo-site/ demo-site/
COPY --from=web /app/frontend/dist frontend/dist

EXPOSE 8000
WORKDIR /app/backend
# Render (and most hosts) pass the port in $PORT
CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000} --proxy-headers --forwarded-allow-ips='*'"]
