"""API REST de InfoSport Agente (Project Break 3).

Contrato: specs/05_api_contrato.md. Swagger en /docs.
Ejecutar en local:  uvicorn app:app --port 8000 --no-access-log
"""
from __future__ import annotations

from fastapi import Depends, FastAPI
from fastapi.concurrency import run_in_threadpool

from config import API_VERSION
from schemas import ApproveIn, AskIn, AskOut, HealthOut
from security import verificar_api_key
from src.service import ejecutar_decision, ejecutar_turno

app = FastAPI(
    title="InfoSport Agente API",
    version=API_VERSION,
    description="Agente multiagente (LangGraph) de deporte municipal de Madrid publicado como servicio. "
                "Las rutas protegidas piden `api_key` en la query (botón **Authorize**).",
)


@app.get("/health", response_model=HealthOut, tags=["servicio"])
def health() -> HealthOut:
    return HealthOut(status="ok", storage="memoria", database="ok", version=API_VERSION)


@app.post("/ask", response_model=AskOut, tags=["agente"], dependencies=[Depends(verificar_api_key)])
async def ask(body: AskIn) -> AskOut:
    datos = await run_in_threadpool(ejecutar_turno, body.pregunta, body.thread_id, body.auto_aprobar, body.imagen_demo)
    return AskOut(**datos)


@app.post("/approve", response_model=AskOut, tags=["agente"], dependencies=[Depends(verificar_api_key)])
async def approve(body: ApproveIn) -> AskOut:
    datos = await run_in_threadpool(ejecutar_decision, body.thread_id, body.aprobado, body.comentario)
    return AskOut(**datos)
