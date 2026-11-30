"""API REST de InfoSport Agente (Project Break 3).

Contrato: specs/05_api_contrato.md. Swagger en /docs.
Ejecutar en local:  uvicorn app:app --port 8000 --no-access-log
"""
from __future__ import annotations

import asyncio
import time
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, HTTPException, Path, Request, status
from fastapi.concurrency import run_in_threadpool
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

import config
from schemas import ApproveIn, AskIn, AskOut, HealthOut, MessageOut
from security import configurar_logs, limitar_peticiones, verificar_api_key
from src import db
from src.service import ejecutar_decision, ejecutar_turno

log = configurar_logs()
RUTAS_PUBLICAS = {"/health", "/docs", "/openapi.json", "/docs/oauth2-redirect", "/redoc", "/"}
PROTEGIDA = [Depends(verificar_api_key), Depends(limitar_peticiones)]


@asynccontextmanager
async def lifespan(_: FastAPI):
    db.init_db()  # create_all: Conversation y Message
    log.info("servicio listo storage=%s timeout_s=%s rate_limit_min=%s cors=%s api_key_configurada=%s",
             db.storage(), config.ASK_TIMEOUT_SECONDS, config.RATE_LIMIT_PER_MINUTE,
             config.CORS_ORIGINS, bool(config.API_KEY))
    yield


app = FastAPI(
    title="InfoSport Agente API",
    version=config.API_VERSION,
    lifespan=lifespan,
    description="Agente multiagente (LangGraph) de deporte municipal de Madrid publicado como servicio. "
                "Las rutas protegidas piden `api_key` en la query (botón **Authorize**).",
)
app.add_middleware(CORSMiddleware, allow_origins=config.CORS_ORIGINS, allow_methods=["GET", "POST"],
                   allow_headers=["*"])


@app.middleware("http")
async def log_peticiones(request: Request, call_next):
    """Una línea por petición protegida: método, ruta, thread_id, duration_ms y status (sin query)."""
    inicio = time.perf_counter()
    respuesta = await call_next(request)
    if request.url.path not in RUTAS_PUBLICAS and request.method != "OPTIONS":
        log.info("method=%s path=%s thread_id=%s duration_ms=%d status=%d", request.method, request.url.path,
                 getattr(request.state, "thread_id", None) or request.path_params.get("thread_id", "-"),
                 (time.perf_counter() - inicio) * 1000,
                 respuesta.status_code)
    return respuesta


async def _con_timeout(funcion, *args):
    try:
        return await asyncio.wait_for(run_in_threadpool(funcion, *args), timeout=config.ASK_TIMEOUT_SECONDS)
    except asyncio.TimeoutError:
        raise HTTPException(status.HTTP_504_GATEWAY_TIMEOUT,
                            f"El turno superó ASK_TIMEOUT_SECONDS={config.ASK_TIMEOUT_SECONDS:g}") from None


@app.get("/", include_in_schema=False)
def raiz() -> dict:
    return {"servicio": "InfoSport Agente API", "docs": "/docs", "health": "/health"}


@app.get("/health", response_model=HealthOut, tags=["servicio"],
         responses={503: {"model": HealthOut, "description": "Base de datos no disponible"}})
def health():
    ok = db.ping()
    cuerpo = HealthOut(status="ok" if ok else "degraded", storage=db.storage(),
                       database="ok" if ok else "error", version=config.API_VERSION)
    return cuerpo if ok else JSONResponse(cuerpo.model_dump(), status_code=503)


@app.post("/ask", response_model=AskOut, tags=["agente"], dependencies=PROTEGIDA)
async def ask(body: AskIn, request: Request) -> AskOut:
    request.state.thread_id = body.thread_id or "(nuevo)"
    datos = await _con_timeout(ejecutar_turno, body.pregunta, body.thread_id, body.auto_aprobar, body.imagen_demo)
    request.state.thread_id = datos["thread_id"]
    return AskOut(**datos)


@app.post("/approve", response_model=AskOut, tags=["agente"], dependencies=PROTEGIDA)
async def approve(body: ApproveIn, request: Request) -> AskOut:
    request.state.thread_id = body.thread_id
    datos = await _con_timeout(ejecutar_decision, body.thread_id, body.aprobado, body.comentario)
    return AskOut(**datos)


@app.get("/threads/{thread_id}/messages", response_model=list[MessageOut], tags=["historial"],
         dependencies=PROTEGIDA)
def mensajes(request: Request, thread_id: str = Path(..., max_length=64)) -> list[MessageOut]:
    request.state.thread_id = thread_id
    return [MessageOut(role=m.role, content=m.content, turno=m.turno, created_at=m.created_at)
            for m in db.listar_mensajes(thread_id)]
