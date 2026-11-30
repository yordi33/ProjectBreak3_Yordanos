# Guion de la presentación · InfoSport Agente (Project Break 3)

Viernes 4 de diciembre, 16:00–18:00 · ≈ 10 min · demo en vivo contra la URL de Render.
Bloques del enunciado: **A · Producto (≈ 4 min)** y **B · Técnico (≈ 6 min)**.

---

## Antes de empezar (15 min antes)

1. **Despertar Render** (el plan gratuito se duerme): abrir <https://infosport-agente.onrender.com/health>
   y esperar a que diga `"storage": "postgresql"`. Volver a abrirlo 1 minuto antes de presentar.
2. Arrancar el front contra Render:
   ```powershell
   cd C:\TheBridge\ProjectBreak3_Yordanos; .venv\Scripts\streamlit run front/streamlit_app.py
   ```
   Comprobar en la barra lateral: «Servicio vivo · almacenamiento: postgresql».
3. Tener abiertas estas pestañas, en este orden:
   1. El front (<http://localhost:8501>)
   2. Swagger: <https://infosport-agente.onrender.com/docs>
   3. Render: el servicio **infosport-agente** (pestañas *Environment* y *Events*) y la base de datos
   4. GitHub: el repo (README, `Dockerfile`, PRs, *Actions*)
   5. `entregables/informe_decisiones.md`
4. Hacer **una pregunta de prueba** en el front para calentar el agente.
5. Tener a mano el **vídeo de respaldo** por si falla la red o Render no despierta.
6. Cámara encendida y la cara visible (lo puntúa la rúbrica).

**No enseñar nunca** el `.env` ni los valores de las variables en Render (solo los nombres).

---

## A · PRODUCTO · ≈ 4 min

### 1. Quién soy y qué es (20 s) · *pantalla: front*

Hola, soy Yordanos López. Os presento **InfoSport Agente**, mi Project Break 3.

Es el mismo asistente de deporte municipal de Madrid de los dos proyectos anteriores, pero ya no
vive en mi portátil: ahora es un **servicio publicado en internet** al que cualquiera con la clave
puede hacerle preguntas.

### 2. El problema y el hilo PB1 → PB2 → PB3 (40 s)

El problema sigue siendo el mismo: si usas los polideportivos municipales de Madrid, la información
está repartida en un reglamento en PDF, en CSV con miles de partidos y en el portal de datos
abiertos.

- En el **Project Break 1** construí un **RAG** que responde con el reglamento y las clasificaciones.
- En el **Project Break 2** ese RAG pasó a ser una herramienta de un **agente multiagente** con
  LangGraph, que además consulta APIs en vivo y te propone un plan que tú apruebas o rechazas.
- En este **Project Break 3** he sacado ese agente de mi máquina: está en esta URL,
  **infosport-agente.onrender.com**, con una API, una base de datos PostgreSQL y un contenedor
  Docker en Render.

### 3. Demo: una pregunta de dominio (1 min 20 s) · *pantalla: front*

Este es el front en Streamlit. Lo importante: **no contiene el agente**. Solo hace peticiones HTTP a
la URL de Render; lo veis arriba a la izquierda, junto con el estado del servicio, que viene de
`/health` y dice que el almacenamiento es PostgreSQL.

> Escribir: **«¿A qué hora abre el polideportivo de Moratalaz y qué normas debo cumplir como usuario?»**

Mientras responde (≈ 10–30 s): la pregunta viaja a Render; allí el supervisor la reparte entre el
especialista de instalaciones, que llama a la API de datos abiertos del Ayuntamiento, y el de
normativa, que consulta el RAG del reglamento.

Aquí está la respuesta, con la fuente de cada dato, y debajo las **tools que se han usado**:
`buscar_polideportivos` y `rag_ask`. Son herramientas reales, no texto inventado.

### 4. HITL: aprobar o rechazar (50 s) · *pantalla: front*

El agente no da el turno por cerrado: propone un **plan** y espera mi decisión. Esto es la llamada a
`POST /approve`.

> Pulsar **Rechazar**.

Si rechazo, el plan se descarta y **no se guarda** en el historial.

> Hacer otra pregunta: **«¿Qué equipo va primero en la clasificación del grupo JDM VIV MBC BEN MIX?»** → **Aprobar**.

Si apruebo, el turno se cierra (`done=true`) y se guarda en PostgreSQL.

### 5. Historial desde la base de datos (30 s) · *pantalla: front*

Lo que veis en el chat no es una lista en la memoria del front: se lee con
`GET /threads/{thread_id}/messages`, que consulta PostgreSQL. Cada mensaje indica su turno y la
hora en que se guardó. El `thread_id` está en la barra lateral; con **Nueva conversación** empieza
otro hilo y los mensajes no se mezclan.

---

## B · TÉCNICO · ≈ 6 min

### 6. El contrato y Swagger (1 min) · *pantalla: /docs*

Esta es la documentación viva de la API, en la URL pública: **/docs**. Antes de escribir código
dejé el contrato por escrito en `specs/05_api_contrato.md`: rutas, cuerpos y códigos de respuesta.

- **Públicas**: `/health` y `/docs`.
- **Con API key**: `/ask`, `/approve` y el historial, porque gastan cuota del LLM o leen datos.

> En Swagger: abrir `POST /ask` → **Try it out** → **Execute** sin pulsar *Authorize* → enseñar el **401**.

Sin clave, 401. Con la clave (botón *Authorize*), `/ask` devuelve el contrato: `respuesta`,
`thread_id`, `done`, `pendiente_hitl`, el plan, las tools y el error.

Además: body inválido → 422; más de 30 peticiones por minuto → 429; un turno que supera el tiempo
máximo → 504. El 429 y el 504 los probé en local, como pide el enunciado, y están en los tests.

### 7. Dónde está el agente (45 s) · *pantalla: GitHub, `app.py` y `src/service.py`*

La ruta `/ask` no reescribe nada: llama a `procesar_turno` del Project Break 2, y `/approve` llama
a `aprobar_plan`. El grafo, las tools y los límites siguen siendo los mismos, y los sigue decidiendo
Python. El front no importa el grafo: solo habla HTTP.

### 8. PostgreSQL y la prueba de vida (1 min) · *pantalla: informe, apartado 4*

Hay dos tablas: `conversation` y `message`, unidas por `thread_id`. Solo se guardan los turnos
**cerrados**: el mensaje del usuario y la respuesta con el plan aprobado.

La prueba que pedía el enunciado: hice un turno en la URL pública, hice un **redeploy** en Render y
el historial de ese hilo seguía devolviendo los mismos mensajes con la misma hora.

Lo que **sí** se pierde en un reinicio es un plan pendiente de aprobar, porque el checkpoint del
grafo sigue en memoria (`MemorySaver`). Por eso el servicio corre con un solo proceso.

### 9. Docker (45 s) · *pantalla: `Dockerfile`*

Una sola imagen con la API, el agente y el RAG. El índice del RAG se construye **en el build**, así
que el contenedor arranca con todo dentro. Escucha en `0.0.0.0` y en el puerto `${PORT:-8000}`,
porque Render inyecta `PORT`. El `.dockerignore` deja fuera el `.env`, el entorno virtual y git.

### 10. Render y los secretos (40 s) · *pantalla: Render, Environment (sin valores)*

En Render hay un **Web Service** con la imagen y un **PostgreSQL** gestionado. Las variables
—`DATABASE_URL`, `API_KEY`, la clave de Gemini, CORS, timeout y rate limit— están en el panel, no en
el repo. Cada merge a `main` redespliega solo.

### 11. Conclusiones: límites, coste y CI/CD (1 min) · *pantalla: informe, apartados 5 y 6*

- **Un límite real: la memoria.** El plan gratuito tiene 512 MB y mi primera imagen llegaba a unos
  800 MB, por el modelo de embeddings. Lo resolví cargando el mismo modelo con los pesos mapeados en
  memoria y un tokenizador más ligero: mismos vectores y un pico de 338 MB.
- Otros dos: un modelo de Gemini saturado tardó 155 s y provocó un 504 (le puse un tiempo máximo por
  llamada), y el *cold start* de 29 s del plan gratuito.
- **Coste**: la infraestructura ahora es gratis; en un plan de pago sería del orden de 13 $ al mes.
  Un turno son 6–9 llamadas al LLM, unos 3.000–5.000 tokens: del orden de una milésima de dólar.
- **CI/CD**: antes de cada deploy, GitHub Actions pasa 65 tests que no llaman al LLM y hace un
  `docker build` comprobando `/health`. Despliego con merge a `main`; volver atrás es el *rollback*
  de Render al deploy anterior.

### 12. Tres fallos y cierre (20 s)

Los tres fallos que documento: el LLM saturado, la memoria y el antivirus, que rompía el HTTPS en
local. En resumen: el agente del Project Break 2 ya es un servicio. Swagger enseña el contrato,
PostgreSQL guarda el historial, Docker y Render lo sirven, y el front habla con esa URL. Gracias.

---

## Si algo falla durante la demo

| Problema | Qué hacer |
|---|---|
| El front dice que no conecta | Render estaba dormido: abrir `/health`, esperar ~30 s y repetir |
| `/ask` tarda mucho o da 504 | Gemini saturado: explicar el límite (es el fallo 1 del informe) y pasar al vídeo de respaldo |
| 429 | Has superado 30 peticiones/min: esperar los segundos que indica |
| Error de certificados en el front | Ejecutar el front desde `.venv` (usa `truststore`) |

## Preguntas que pueden hacer

- **¿Por qué la API key va en la query y no en una cabecera?** Para poder probarla desde Swagger
  con *Authorize*, como en los workouts. En producción real iría en una cabecera.
- **¿Qué pasa si dos personas aprueban a la vez?** Cada `thread_id` tiene un candado: dos peticiones
  al mismo hilo no ejecutan el grafo a la vez.
- **¿Por qué no varias réplicas?** El checkpoint del grafo está en memoria; con varias réplicas un
  `/approve` podría llegar a una instancia que no tiene el plan. Antes habría que llevarlo a Postgres.
- **¿El RAG es un servicio aparte?** No: va dentro de la misma imagen, como pedía el enunciado.
- **¿Qué pasa si se cae la base de datos?** `/health` devuelve 503 con `database: error`.
