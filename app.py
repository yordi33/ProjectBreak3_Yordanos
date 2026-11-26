"""API REST de InfoSport Agente (Project Break 3).

Contrato: specs/05_api_contrato.md. Swagger en /docs.
Ejecutar en local:  uvicorn app:app --port 8000 --no-access-log
"""
from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Path
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse

from config import API_VERSION
from schemas import ApproveIn, AskIn, AskOut, HealthOut, MessageOut
from security import verificar_api_key
from src import db
from src.service import ejecutar_decision, ejecutar_turno


@asynccontextmanager
async def lifespan(_: FastAPI):
    db.init_db()  # create_all: Conversation y Message
    yield


app = FastAPI(
    title="InfoSport Agente API",
    version=API_VERSION,
    lifespan=lifespan,
    description="Agente multiagente (LangGraph) de deporte municipal de Madrid publicado como servicio. "
                "Las rutas protegidas piden `api_key` en la query (botón **Authorize**).",
)


@app.get("/health", response_model=HealthOut, tags=["servicio"],
         responses={503: {"model": HealthOut, "description": "Base de datos no disponible"}})
def health():
    ok = db.ping()
    cuerpo = HealthOut(status="ok" if ok else "degraded", storage=db.storage(),
                       database="ok" if ok else "error", version=API_VERSION)
    return cuerpo if ok else JSONResponse(cuerpo.model_dump(), status_code=503)


@app.post("/ask", response_model=AskOut, tags=["agente"], dependencies=[Depends(verificar_api_key)])
async def ask(body: AskIn) -> AskOut:
    datos = await run_in_threadpool(ejecutar_turno, body.pregunta, body.thread_id, body.auto_aprobar, body.imagen_demo)
    return AskOut(**datos)


@app.post("/approve", response_model=AskOut, tags=["agente"], dependencies=[Depends(verificar_api_key)])
async def approve(body: ApproveIn) -> AskOut:
    datos = await run_in_threadpool(ejecutar_decision, body.thread_id, body.aprobado, body.comentario)
    return AskOut(**datos)


@app.get("/threads/{thread_id}/messages", response_model=list[MessageOut], tags=["historial"],
         dependencies=[Depends(verificar_api_key)])
def mensajes(thread_id: str = Path(..., max_length=64)) -> list[MessageOut]:
    return [MessageOut(role=m.role, content=m.content, turno=m.turno, created_at=m.created_at)
            for m in db.listar_mensajes(thread_id)]
