# syntax=docker/dockerfile:1
# InfoSport Agente API: una sola imagen con API (FastAPI) + agente (LangGraph) + RAG (Chroma).
FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    HF_HUB_DISABLE_TELEMETRY=1 \
    ANONYMIZED_TELEMETRY=False

WORKDIR /app

# 1) Dependencias primero: esta capa se reaprovecha mientras requirements.txt no cambie
COPY requirements.txt .
# Secreto OPCIONAL "ca": solo en local, si un antivirus inspecciona el HTTPS
# (docker build --secret id=ca,src=certs/ca_bundle.pem …). En Render y en CI no se pasa y no cambia nada.
RUN --mount=type=secret,id=ca,required=false \
    if [ -f /run/secrets/ca ]; then export PIP_CERT=/run/secrets/ca; fi; \
    pip install -r requirements.txt

# 2) Código, corpus (data/) e imagen de demo (assets/). .dockerignore deja fuera .env, .venv, .git y output/
COPY . .

# 3) RAG dentro de la imagen, construido en el build (no al arrancar): descarga el modelo de
#    embeddings local (fastembed) y crea el índice Chroma en output/. No necesita la clave del LLM.
RUN --mount=type=secret,id=ca,required=false \
    if [ -f /run/secrets/ca ]; then export SSL_CERT_FILE=/run/secrets/ca REQUESTS_CA_BUNDLE=/run/secrets/ca; fi; \
    python main.py --prepare --index

# 4) Usuario sin privilegios
RUN useradd --create-home --uid 1000 app && chown -R app:app /app
USER app

EXPOSE 8000
# Render inyecta PORT. Un solo proceso: el checkpoint del grafo (MemorySaver) vive en memoria.
# --no-access-log: el access log de uvicorn imprimiría la query con ?api_key=...
CMD ["sh", "-c", "uvicorn app:app --host 0.0.0.0 --port ${PORT:-8000} --no-access-log"]
