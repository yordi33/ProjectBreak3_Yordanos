# Spec 05 — Contrato HTTP del servicio (Project Break 3)

> Escrito **antes** del código de la API (Spec-Driven Development). Fija rutas, bodies y códigos;
> la implementación (`app.py`, `schemas.py`, `security.py`) tiene que cumplirlo. Si cambia el
> comportamiento, se cambia primero aquí.

## Principio
La API **no reescribe el agente**: cada ruta llama a las funciones del PB2
(`procesar_turno`, `aprobar_plan` en `src/agent.py`). La lógica del grafo, las tools, los
límites (`MAX_TURNS`, `MAX_STEPS`, `MAX_ITER`) y `done` siguen decidiéndose en Python, dentro
del agente. El front solo habla HTTP: no importa `src/graph.py` ni ejecuta tools.

## Rutas

| Método | Ruta | `api_key` | Qué hace | Respuesta |
|---|---|---|---|---|
| GET | `/health` | No | Pulso del servicio y de la base de datos | `HealthOut` |
| GET | `/docs` | No | Swagger generado por FastAPI | HTML |
| POST | `/ask` | Sí | Un turno del agente | `AskOut` |
| POST | `/approve` | Sí | HITL: aprobar o rechazar el plan pendiente | `AskOut` |
| GET | `/threads/{thread_id}/messages` | Sí | Historial del hilo leído de PostgreSQL | `list[MessageOut]` |

La `api_key` va en la **query** (`?api_key=...`), como en los workouts, para poder probarla desde
Swagger con el botón *Authorize*.

## Schemas (Pydantic)

```text
AskIn
  pregunta: str          1..500 caracteres (MAX_MENSAJE del PB2)
  thread_id: str | None  si no llega, la API crea uno nuevo ("infosport-xxxxxxxx")
  auto_aprobar: bool     por defecto true: si el turno queda en HITL, la API lo aprueba sola
  imagen_demo: bool      por defecto false: adjunta assets/imagen_demo.png (tool multimodal)

AskOut
  respuesta: str         texto del agente ("" si hubo error)
  thread_id: str
  done: bool             true solo tras una aprobación humana (o auto_aprobar)
  pendiente_hitl: bool   true si el plan espera POST /approve
  plan: list[str]        plan propuesto por el agente
  tools: list[str]       tools ejecutadas en el turno (para ver que el RAG o la API externa se usaron)
  error: str | None      error de negocio del agente (mensaje vacío, plan pendiente, límite de turnos…)

ApproveIn
  thread_id: str
  aprobado: bool         true aprueba, false rechaza
  comentario: str        opcional, por defecto ""

MessageOut
  role: "user" | "assistant"
  content: str
  turno: int
  created_at: datetime   orden temporal (la lista va ordenada de más antiguo a más reciente)

HealthOut
  status: "ok" | "degraded"
  storage: str           dialecto de la base de datos ("postgresql")
  database: "ok" | "error"
  version: str
```

## Códigos HTTP

| Situación | Código |
|---|---|
| Turno ejecutado (aunque el agente devuelva un `error` de negocio en el body) | 200 |
| Body inválido (falta `pregunta`, tipos incorrectos, texto demasiado largo) | 422 |
| Sin `api_key` o clave incorrecta en ruta protegida | 401 |
| Servicio sin `API_KEY` configurada | 503 |
| Más de `RATE_LIMIT_PER_MINUTE` peticiones por minuto y cliente | 429 (con `Retry-After`) |
| El turno supera `ASK_TIMEOUT_SECONDS` | 504 |
| `/health` con la base de datos caída | 503 (`status: degraded`) |

## Flujo de `/ask`
1. Valida el body (422) y la `api_key` (401/503) y aplica el rate limit (429).
2. Asegura la fila `Conversation` de ese `thread_id`.
3. Ejecuta `procesar_turno` con el timeout (504).
4. Si queda en HITL y `auto_aprobar=true` → `aprobar_plan(aprobar=True)`.
5. **Si el turno queda cerrado (`done=true`)**: guarda el mensaje `user` y el `assistant` en
   PostgreSQL y hace commit.

Con `auto_aprobar=false` la respuesta vuelve con `pendiente_hitl=true` y no se guarda nada
hasta que `POST /approve` lo cierre. Si se rechaza, el plan se descarta (`done=false`) y el turno
no pasa al historial; el hilo sigue abierto para otro pedido.

## Persistencia
- Tablas (SQLModel): `Conversation(thread_id PK, created_at, updated_at)` y
  `Message(id, thread_id FK, role, content, turno, created_at)`. `create_all` al arrancar.
- `DATABASE_URL` sale del entorno. Si empieza por `postgres://` o `postgresql://` se normaliza a
  `postgresql+psycopg://` (driver psycopg 3).
- El checkpoint del grafo sigue en `MemorySaver` (memoria del proceso): un reinicio pierde un
  HITL a medias, pero no el historial de turnos cerrados, que está en PostgreSQL.

## Seguridad y logs
- `API_KEY`, `RATE_LIMIT_PER_MINUTE`, `ASK_TIMEOUT_SECONDS` y `CORS_ORIGINS` salen del entorno.
- Una línea de log por petición protegida: método, ruta, `thread_id`, `duration_ms`, `status`.
  Nunca la `API_KEY`, la clave del LLM ni la `DATABASE_URL` (el access log de uvicorn se
  desactiva porque imprimiría la query con la `api_key`).
- Un único proceso (`uvicorn` sin `--workers`), porque `MemorySaver` vive en memoria.
