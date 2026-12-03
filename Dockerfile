FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONUTF8=1 \
    PIP_NO_CACHE_DIR=1 \
    HOST=0.0.0.0 \
    PORT=7860 \
    KORILOOP_DATA_DIR=/app/data \
    HF_HOME=/app/data/hf_cache

# Hugging Face Spaces runs Docker containers as non-root UID 1000.
RUN useradd -m -u 1000 user

WORKDIR /app

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY backend ./backend
COPY frontend ./frontend
COPY run.py pyproject.toml .env.example ./

RUN mkdir -p /app/data /app/data/tts_cache /app/data/recordings /app/data/hf_cache \
    && chown -R user:user /app

USER user

EXPOSE 7860

CMD ["sh", "-c", "uvicorn backend.app:app --host 0.0.0.0 --port ${PORT:-7860}"]
