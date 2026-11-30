# InfoSport Agente · Project Break 3 (MLOps: API, datos y deploy)

El agente multiagente del **Project Break 2** (deporte municipal de Madrid: reglamento de
instalaciones, Juegos Deportivos Municipales, polideportivos, tiempo y lectura de carteles),
publicado como **servicio**: API REST con FastAPI y Swagger, historial en **PostgreSQL**, imagen
**Docker**, despliegue en **Render** y un front **Streamlit** que solo habla HTTP con la URL pública.

> Proyecto individual de Yordanos López Díaz · Bootcamp The Bridge · pieza 3 de 3:
> **PB1** RAG ([yordi33/Project_Break](https://github.com/yordi33/Project_Break)) →
> **PB2** agente LangGraph ([yordi33/ProjectBreak2_Yordanos](https://github.com/yordi33/ProjectBreak2_Yordanos)) →
> **PB3** este servicio.

| | |
|---|---|
| **URL del servicio (Render)** | <https://infosport-agente.onrender.com> |
| Swagger | <https://infosport-agente.onrender.com/docs> |
| Health | <https://infosport-agente.onrender.com/health> |
| Contrato HTTP (escrito antes del código) | [specs/05_api_contrato.md](specs/05_api_contrato.md) |
| Informe de decisiones | [entregables/informe_decisiones.md](entregables/informe_decisiones.md) |
| README del agente (PB2) | [docs/README_pb2.md](docs/README_pb2.md) |

---

## 1. Arquitectura

```
Front Streamlit (en local)                      front/streamlit_app.py · solo HTTP
        │  HTTPS   API_BASE_URL = URL de Render
        ▼
FastAPI  +  agente PB2  +  RAG (Chroma)          ← un solo contenedor (Dockerfile) en Render
        │  /health  /docs  /ask  /approve  /threads/{id}/messages
        │  DATABASE_URL                                   │ GOOGLE_API_KEY
        ▼                                                 ▼
PostgreSQL managed (Render)                       Gemini API (LLM) · datos.madrid.es · Open-Meteo
```

- La API **no reescribe el grafo**: `/ask` llama a `procesar_turno` y `/approve` a `aprobar_plan`
  del PB2 (`src/agent.py`) a través de `src/service.py`.
- El **historial de turnos cerrados** va a PostgreSQL (tablas `conversation` y `message`).
- El **checkpoint del grafo** sigue en `MemorySaver` (memoria del proceso): un reinicio pierde un
  HITL a medias, pero no el historial. Por eso el servicio corre con **un solo proceso**.

## 2. Contrato HTTP

Detalle completo (schemas y códigos) en [specs/05_api_contrato.md](specs/05_api_contrato.md).

| Método | Ruta | `api_key` | Qué hace |
|---|---|---|---|
| GET | `/health` | No | Pulso del servicio; indica que el almacenamiento es `postgresql` |
| GET | `/docs` | No | Swagger con los schemas |
| POST | `/ask` | Sí | Un turno del agente (`AskIn` → `AskOut`) |
| POST | `/approve` | Sí | HITL: aprobar o rechazar el plan (`ApproveIn` → `AskOut`) |
| GET | `/threads/{thread_id}/messages` | Sí | Historial del hilo leído de PostgreSQL (`list[MessageOut]`) |

- `AskIn`: `pregunta`, `thread_id` (opcional), `auto_aprobar` (por defecto `true`), `imagen_demo` (por defecto `false`).
- `AskOut`: `respuesta`, `thread_id`, `done`, `pendiente_hitl`, `plan`, `tools`, `error`.
- `ApproveIn`: `thread_id`, `aprobado`, `comentario`.
- `MessageOut`: `role`, `content`, `turno`, `created_at` (orden temporal).

| Situación | Código |
|---|---|
| Sin `api_key` o clave incorrecta | 401 |
| Body inválido | 422 |
| Servicio sin `API_KEY` configurada | 503 |
| Más de `RATE_LIMIT_PER_MINUTE` peticiones por minuto | 429 |
| El turno supera `ASK_TIMEOUT_SECONDS` | 504 |

## 3. Estructura

```
ProjectBreak3_Yordanos/
├── app.py                 # FastAPI: rutas, CORS, timeout y log por petición
├── schemas.py             # AskIn, AskOut, ApproveIn, MessageOut, HealthOut
├── security.py            # API key, rate limit, filtro de logs sin secretos
├── config.py              # rutas, modelos, límites del agente y variables del servicio
├── src/
│   ├── service.py         # API ↔ agente (procesar_turno / aprobar_plan) + guardado del turno
│   ├── db.py, models.py   # SQLModel: engine, create_all, Conversation y Message
│   ├── agent.py, graph.py # agente y grafo del PB2 (sin cambios de lógica)
│   └── tools/             # allowlist del PB2 (RAG, APIs, hora, multimodal)
├── rag/                   # RAG del PB1/PB2 (se indexa dentro de la imagen Docker)
├── data/  assets/         # corpus y cartel de ejemplo
├── front/streamlit_app.py # cliente HTTP (no importa el grafo)
├── Dockerfile  .dockerignore  docker-compose.yml
├── specs/                 # SDD: contratos escritos antes del código (05 = API)
├── tests/                 # pytest: agente, RAG, tools y API (sin LLM ni red)
└── entregables/           # informe del PB3 (y entregables del PB2 en entregables/pb2/)
```

## 4. Puesta en marcha en local

Requisitos: Python 3.10+ (probado con 3.13) y Docker Desktop.

```bash
git clone https://github.com/yordi33/ProjectBreak3_Yordanos.git
cd ProjectBreak3_Yordanos
python -m venv .venv
.venv\Scripts\activate            # Windows  (Mac/Linux: source .venv/bin/activate)
pip install -r requirements-dev.txt
cp .env.example .env              # rellena GOOGLE_API_KEY y API_KEY
```

**PostgreSQL en local** (contenedor en el puerto 5433, ya configurado en `.env.example`):

```bash
docker compose up -d db
```

**Índice del RAG** (solo la primera vez en local; en Docker se construye en el build):

```bash
python main.py --prepare --index
```

**API**:

```bash
uvicorn app:app --port 8000 --no-access-log
```

- Swagger: <http://127.0.0.1:8000/docs> → botón **Authorize** → pega tu `API_KEY` → prueba `POST /ask`
  con `auto_aprobar=true`.
- Health: <http://127.0.0.1:8000/health>

**Front** (en otra terminal):

```bash
pip install -r front/requirements.txt
cp front/.env.example front/.env  # API_BASE_URL y API_KEY
streamlit run front/streamlit_app.py
```

## 5. Docker

La imagen lleva la API, el agente, el corpus y el **índice del RAG construido en el `docker build`**
(`python main.py --prepare --index`, que descarga el modelo de embeddings local y crea Chroma).
Escucha en `0.0.0.0:${PORT:-8000}`.

```bash
docker build -t infosport-api .
docker run --rm -p 8000:8000 --env-file .env \
  -e DATABASE_URL=postgresql://infosport:infosport@host.docker.internal:5433/infosport \
  infosport-api
curl http://localhost:8000/health
```

O todo junto (Postgres + API): `docker compose up --build`.

## 6. Despliegue en Render

1. **PostgreSQL**: *New → PostgreSQL* (plan free). Copia su **Internal Database URL**.
2. **Web Service**: *New → Web Service* → conecta este repositorio → rama `main` → runtime **Docker**.
   - Health check path: `/health`
   - Auto-deploy: activado (cada push a `main` redespliega).
3. **Variables de entorno** en el panel del Web Service (nunca en el repo):

| Variable | Valor |
|---|---|
| `DATABASE_URL` | Internal Database URL del PostgreSQL (`postgres://…` se normaliza solo) |
| `API_KEY` | clave de demo (la que se envía al profesorado por el canal de entrega) |
| `GOOGLE_API_KEY` | clave de Gemini |
| `CORS_ORIGINS` | `http://localhost:8501` |
| `ASK_TIMEOUT_SECONDS` | `300` |
| `RATE_LIMIT_PER_MINUTE` | `30` |

4. Comprueba `https://infosport-agente.onrender.com/health` (debe decir `"storage": "postgresql"`) y `/docs`.
5. Front contra Render: en `front/.env` pon `API_BASE_URL=https://infosport-agente.onrender.com` y
   arranca `streamlit run front/streamlit_app.py`.

> En el plan gratuito el servicio se duerme tras 15 min sin tráfico: abre `/health` un minuto antes
> de la demo.

## 7. Tests

```bash
pytest -q
```

Sin red ni cuota: el LLM es un doble de prueba y la API usa una SQLite temporal. Cubren el agente,
el RAG, las tools y la API (401, 422, 429, 503, 504, HITL, historial, hilos separados y que la
`api_key` no aparece en el log). El CI de GitHub Actions ejecuta los tests y un `docker build` con
comprobación de `/health` contra un Postgres de servicio.

## 8. Seguridad

- Secretos solo en `.env` (ignorado por git) y en el panel de Render. `.dockerignore` deja fuera
  `.env`, `.venv` y `.git`.
- El log de cada petición protegida guarda método, ruta, `thread_id`, `duration_ms` y `status`;
  nunca la `api_key`, la clave del LLM ni la `DATABASE_URL`. El access log de uvicorn está
  desactivado (`--no-access-log`) porque imprimiría `?api_key=` en la URL.

## 9. Solución de problemas

- **`CERTIFICATE_VERIFY_FAILED` en `docker build` o en el contenedor (Windows con antivirus que
  inspecciona HTTPS, p. ej. Avast).** Solo en local:
  ```bash
  python scripts/ca_bundle_windows.py                       # crea certs/ca_bundle.pem (ignorado por git)
  docker build --secret id=ca,src=certs/ca_bundle.pem -t infosport-api .
  docker run --rm -p 8000:8000 --env-file .env \
    -e DATABASE_URL=postgresql://infosport:infosport@host.docker.internal:5433/infosport \
    -v "$PWD/certs/ca_bundle.pem:/certs/ca.pem:ro" -e SSL_CERT_FILE=/certs/ca.pem -e REQUESTS_CA_BUNDLE=/certs/ca.pem \
    infosport-api
  ```
  En Render y en GitHub Actions no hace falta.
- **Memoria.** El servicio cabe en 512 MB (pico medido: 338 MB con `docker run -m 512m`) gracias a
  que las preguntas se embeben con una copia del modelo con pesos mapeados en memoria (ver informe).
- **El primer `/ask` tras un rato tarda más.** El plan gratuito de Render duerme el servicio; la
  primera petición lo despierta (cold start).

## 10. Git

`main` (lo que despliega Render) ← `develop` (integración) ← ramas por bloque:
`feature/contrato-api`, `feature/api-ask`, `feature/postgres-historial`, `feature/seguridad-logs`,
`fix/llm-timeout`, `feature/front-url-render`, `feature/dockerfile`, `docs/informe`.
