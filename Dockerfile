# FinalTake: single container serving the API and the built web app.
# Build:  docker build -t finaltake .
# Run:    docker run -p 8000:8000 -v finaltake-data:/data -v finaltake-models:/models finaltake

FROM node:22-slim AS web
WORKDIR /web
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY backend/requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY backend/finaltake ./finaltake
COPY --from=web /web/dist ./static
RUN useradd --create-home --uid 10001 finaltake && mkdir -p /data /models && chown finaltake /data /models
USER finaltake
ENV FINALTAKE_DATA_DIR=/data \
    FINALTAKE_STATIC_DIR=/app/static \
    HF_HOME=/models \
    PYTHONUNBUFFERED=1
EXPOSE 8000
CMD ["uvicorn", "finaltake.api:app", "--host", "0.0.0.0", "--port", "8000"]
