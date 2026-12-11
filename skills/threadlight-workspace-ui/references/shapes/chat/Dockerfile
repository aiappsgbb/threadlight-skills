# Chat workspace image. Build context is the repo root (see azure.yaml).
# MCR base: ACR Tasks builds hit Docker Hub anonymous pull limits.
FROM mcr.microsoft.com/oryx/python:3.12
WORKDIR /app
COPY src/workspace/requirements.lock /app/requirements.lock
# Exact, hashed pins (includes aiohttp, needed by azure.identity.aio).
RUN pip install --no-cache-dir --require-hashes -r /app/requirements.lock
COPY src/workspace/app.py /app/app.py
COPY src/workspace/static/ /app/static/
# A numeric USER works even where useradd is unavailable.
RUN useradd -u 10001 -M -s /usr/sbin/nologin app || true
USER 10001
EXPOSE 8080
CMD ["python", "-m", "uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8080"]
