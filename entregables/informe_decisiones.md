# Informe de decisiones · InfoSport Agente (Project Break 3 · MLOps)

> El agente multiagente del PB2 (deporte municipal de Madrid), publicado como servicio:
> API FastAPI + PostgreSQL + Docker + Render, y un front Streamlit que solo habla HTTP.
>
> **URL enviada al profesorado:** <https://infosport-agente.onrender.com> · Swagger en
> <https://infosport-agente.onrender.com/docs> (la API key de demo va por el canal de entrega).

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

URL: **https://infosport-agente.onrender.com** (Web Service Docker + PostgreSQL free, región Frankfurt).

1. `GET /health` → `{"status":"ok","storage":"postgresql","database":"ok","version":"1.0.0"}`
   (29 s en la primera petición: el servicio estaba dormido; 0,6 s después).
2. `POST /ask` con `auto_aprobar=true` y la pregunta «¿Qué normas debo cumplir como usuario de una
   piscina municipal?» → 200 en 12,8 s, `tools: ["rag_ask"]`, `done: true`,
   `thread_id: infosport-4f6c5065`.
3. `GET /threads/infosport-4f6c5065/messages` → `user` y `assistant` del turno 1, guardados a las
   17:28:42 UTC.
4. **Redeploy manual** en Render (*Manual Deploy → Deploy latest commit*).
5. Tras el redeploy, `GET /threads/infosport-4f6c5065/messages` devuelve **los mismos dos mensajes
   con la misma hora**: el historial vive en PostgreSQL, no en el contenedor.

También en la URL pública: `/ask` sin clave → 401; `auto_aprobar=false` → `pendiente_hitl=true` y
`/approve` lo cierra o lo rechaza; el front Streamlit con `API_BASE_URL` = esa URL hizo un turno
completo (pregunta → plan → Aprobar → historial leído de la API).

## 5. Conclusiones de arquitectura y coste

**Piezas.** Front Streamlit en local (solo HTTP) → **un Web Service** en Render con API + agente +
RAG en la misma imagen → **PostgreSQL managed** de Render; fuera, la API de Gemini y dos APIs
públicas (datos.madrid.es y Open-Meteo). La API va en **un solo contenedor** porque el agente y el
RAG se llaman en el mismo proceso: separar el RAG en otro servicio añadiría red, latencia y otro
despliegue sin ganar nada a esta escala, y el checkpoint del grafo (`MemorySaver`) obliga además a
un único proceso.

**Límites que se notaron de verdad.**
- **RAM**: el plan free tiene 512 MB y la primera imagen llegaba a ~800 MB en un turno (fallo 2).
  Tras el cambio del modelo de preguntas, el pico medido con `docker run -m 512m` es 338 MB.
- **LLM saturado**: un modelo tardó 155 s en responder y tumbó un turno con 504 (fallo 1). Con
  timeout por llamada y el modelo lite primero, los turnos en Render tardan 8–13 s.
- **Cold start**: el plan free duerme el servicio tras 15 min sin tráfico; la primera petición
  tardó 29 s. En la demo hay que abrir `/health` un minuto antes.

**Escalado.** El primer paso con más usuarios sería **subir de plan** (más RAM y CPU, y sin
dormirse). No se montan varias réplicas ni colas: `MemorySaver` vive en memoria del proceso y con
réplicas un `/approve` podría llegar a una instancia que no tiene el plan pendiente; antes habría
que llevar el checkpoint a Postgres.

**Dos facturas (orden de magnitud).**
- **Infraestructura**: ahora **0 €/mes** (Web Service free + PostgreSQL free, que caduca a los
  30 días). Para producción sin dormirse, el plan de pago más pequeño de Web Service y de Postgres
  rondan los 7 $ y 6 $ al mes: **≈ 13 $/mes** (precios de render.com/pricing al consultarlo; a
  confirmar).
- **Tokens de un `/ask`** (medido con `usage_metadata` de Gemini): **6–9 llamadas**, **≈ 2.900–4.900
  tokens de entrada y ≈ 600 de salida** (supervisor, especialistas, RAG y síntesis). Con precios de
  referencia de un modelo *flash-lite* (del orden de 0,10 $ por millón de tokens de entrada y
  0,40 $ por millón de salida), un turno cuesta **≈ 0,001 $**: mil preguntas, ≈ 1 $. En la demo se
  usa la capa gratuita de Google AI Studio, cuyo límite real es la cuota por minuto, no el dinero.

## 6. Conclusiones de CI/CD

- **Qué se comprueba antes de cada deploy.** El workflow `.github/workflows/tests.yml` ya lo hace en
  cada push y PR a `develop` y `main`: (1) `pytest` con 65 tests que **no llaman al LLM ni a la red**
  (LLM falso, SQLite temporal) y cubren 401/422/429/503/504, HITL e historial; (2) **`docker build`**
  de la imagen real (con el índice del RAG) y `docker run` contra un Postgres de servicio hasta que
  `/health` responde. La PR `develop → main` se mergeó con los dos jobs en verde.
- **Dónde están los secretos.** En local, en `.env` (en `.gitignore` y en `.dockerignore`); en
  producción, en las variables del panel de Render. Nunca en el repositorio (cualquiera podría
  usarlos y quedan en el historial de git) ni en los logs: el log de la API no imprime la query, el
  access log de uvicorn está desactivado y un filtro tacha `api_key=` si aparece.
- **Cómo se despliega.** Push (merge de PR) a `main` → Render reconstruye la imagen con el
  Dockerfile y la publica (auto-deploy). **Rollback**: en Render, *Deploys → Rollback* al deploy
  anterior que funcionaba (o `git revert` en `main`, que vuelve a desplegar). El historial no se
  pierde en ninguno de los dos casos porque está en Postgres.
- **Desarrollo frente a producción.** El mismo código y la misma imagen; lo que cambia son las
  variables: en local, `.env` con Postgres en Docker (`localhost:5433`), timeout corto para probar el
  504 y la URL local en el front; en Render, `DATABASE_URL` interna del Postgres managed,
  `ASK_TIMEOUT_SECONDS=300` y el front apuntando a la URL pública.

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
