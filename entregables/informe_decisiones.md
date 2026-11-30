# Informe de decisiones · InfoSport Agente (Project Break 3 · MLOps)

> El agente multiagente del PB2 (deporte municipal de Madrid), publicado como servicio:
> API FastAPI + PostgreSQL + Docker + Render, y un front Streamlit que solo habla HTTP.
>
> **URL enviada al profesorado:** `https://<servicio>.onrender.com` _(pendiente del despliegue)_

## 1. Sistema desplegado

```
┌──────────────────────────┐   HTTPS · ?api_key=…    ┌──────────────────────────────────────────┐
│ Front Streamlit (local)  │ ──────────────────────► │ Render · Web Service (1 contenedor Docker)│
│ front/streamlit_app.py   │  /health /ask /approve  │  FastAPI (app.py)                         │
│ solo HTTP: no importa    │  /threads/{id}/messages │   └─ src/service.py                       │
│ el grafo ni las tools    │ ◄────────────────────── │       └─ agente PB2 (LangGraph + MemorySaver)│
└──────────────────────────┘        JSON             │           ├─ RAG: Chroma + fastembed (en la imagen)
                                                     │           └─ tools: datos.madrid.es, Open-Meteo, hora, visión
                                                     └──────────────┬───────────────┬───────────┘
                                                      DATABASE_URL  │               │ GOOGLE_API_KEY
                                                                    ▼               ▼
                                                   ┌──────────────────────┐  ┌──────────────┐
                                                   │ Render · PostgreSQL  │  │ Gemini API   │
                                                   │ conversation/message │  │ (LLM)        │
                                                   └──────────────────────┘  └──────────────┘
```

## 2. Contrato: qué es público y qué lleva `api_key`

El contrato se escribió antes del código en [specs/05_api_contrato.md](../specs/05_api_contrato.md).

| Ruta | Pública | Por qué |
|---|---|---|
| `GET /health` | Sí | Render la usa como health check y el front la consulta sin clave |
| `GET /docs` | Sí | El profesorado tiene que poder ver el contrato sin credenciales |
| `POST /ask` | No (`api_key`) | Gasta cuota del LLM: abierta sería una factura sin control |
| `POST /approve` | No (`api_key`) | Cierra turnos y escribe en la base de datos |
| `GET /threads/{id}/messages` | No (`api_key`) | Devuelve conversaciones guardadas |

Sin clave o con una incorrecta → 401; servicio sin `API_KEY` → 503; body inválido → 422;
más de `RATE_LIMIT_PER_MINUTE` → 429; turno por encima de `ASK_TIMEOUT_SECONDS` → 504.

## 3. Datos: qué hay en PostgreSQL y qué se pierde al reiniciar

- **PostgreSQL** (SQLModel, `create_all` al arrancar):
  - `conversation(thread_id PK, created_at, updated_at)`
  - `message(id, thread_id FK, role, content, turno, created_at)`

  Solo se guardan **turnos cerrados**: cuando el plan se aprueba (`done=true`) se escriben el
  mensaje del usuario y la respuesta con el plan aprobado, en una sola transacción. Un plan
  rechazado no pasa al historial.
- **En memoria (`MemorySaver`)**: el checkpoint del grafo de cada `thread_id`, incluido un plan que
  espera aprobación. **Si el servicio se reinicia (redeploy, caída o el free tier que se duerme),
  ese HITL a medias se pierde**: el front recibe «No hay ningún plan pendiente» al aprobar y hay que
  repetir la pregunta. El historial de turnos cerrados no se pierde porque está en PostgreSQL. Llevar
  el checkpoint de LangGraph a Postgres queda fuera del alcance; por la misma razón el servicio
  corre con un solo proceso de uvicorn (varios procesos no compartirían la memoria del grafo).

## 4. Prueba de vida

_(pendiente del despliegue: turno cerrado en la URL pública → redeploy → `GET …/messages` sigue
devolviéndolo)_

## 5. Conclusiones de arquitectura y coste

_(pendiente del despliegue)_

## 6. Conclusiones de CI/CD

_(pendiente del despliegue)_

## 7. Tres fallos y qué haría después

1. **El LLM saturado tumbaba el turno (504).** Probando el front en local, `gemini-3.5-flash`
   tardó **155 s** en responder a un simple «ok» porque la API estaba saturada; con varias llamadas
   por turno, el turno pasó de 300 s y la API devolvió 504. Dos modelos de la lista del PB2 ya
   estaban retirados (404). Solución: timeout de 30 s por llamada (`LLM_TIMEOUT_S`) que salta al
   siguiente modelo, y `gemini-3.5-flash-lite` (≈2 s) primero. El mismo turno bajó a ≈20 s.
   Después: medir latencia por modelo y elegir el orden en caliente.
2. **La imagen no cabía en 512 MB de RAM (plan gratuito de Render).** Con el contenedor arrancado,
   un turno subía a **777–811 MB**. Medido por partes: la API y las librerías ≈ 206 MB, y el modelo
   de embeddings de las preguntas ≈ 600 MB (ONNX Runtime con optimizaciones de grafo + el
   `tokenizer.json` de 250 000 piezas, que solo él ocupaba 278 MB). Solución sin cambiar los
   vectores: en el `docker build` se guarda una copia del mismo modelo con los **pesos en un
   fichero externo que ONNX Runtime mapea en memoria** (de la tabla de vocabulario solo se cargan
   las filas usadas) y se usa el **tokenizador SentencePiece** original (54 MB, mismos ids). Coseno
   1,000000 frente a fastembed en todas las preguntas probadas. Resultado con el contenedor
   limitado a 512 MB (`docker run -m 512m`): **170 MB al arrancar y 338 MB de pico** con turnos de
   RAG, API, partidos y multimodal, sin OOM. Después: vigilar la métrica de memoria de Render.
3. **El antivirus rompía el HTTPS en local (Docker y Python).** Avast inspecciona el HTTPS con su
   propio certificado raíz; `pip` dentro del `docker build` fallaba con `CERTIFICATE_VERIFY_FAILED`
   y lo mismo las llamadas a Gemini desde el contenedor. En Render y en GitHub Actions no pasa.
   Solución solo para desarrollo: `scripts/ca_bundle_windows.py` exporta los certificados de Windows
   y se pasan al build como **secreto opcional** (`--secret id=ca,…`, nunca se copia a la imagen) y
   al contenedor local con `SSL_CERT_FILE`. Después: documentarlo en el README como paso de
   «solución de problemas» y no depender de él en ningún entorno compartido.
