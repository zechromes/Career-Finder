# One container serves the API and the built Vue app (FastAPI serves frontend/dist).

# Build the frontend.
FROM node:22-slim AS frontend
WORKDIR /app/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

# Run the API.
FROM python:3.12-slim
# Tesseract reads scanned resumes (OCR).
RUN apt-get update \
    && apt-get install -y --no-install-recommends tesseract-ocr \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY backend/requirements.txt backend/requirements.txt
RUN pip install --no-cache-dir -r backend/requirements.txt
COPY backend/ backend/
COPY docs/prompts/ docs/prompts/
COPY --from=frontend /app/frontend/dist frontend/dist

# Saved data (backend/paths.py STORAGE_DIR); mount a volume here so it survives redeploys.
VOLUME /app/storage

ENV PYTHONUNBUFFERED=1 PORT=8000
EXPOSE 8000
# One worker only: runs, cancellation and retries live in this process's memory.
CMD exec python -m uvicorn backend.app:app --host 0.0.0.0 --port "$PORT" --workers 1
