"""Contrato Pydantic de la API (ver specs/05_api_contrato.md)."""
from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from config import MAX_MENSAJE


class AskIn(BaseModel):
    pregunta: str = Field(..., min_length=1, max_length=MAX_MENSAJE,
                          examples=["¿Qué normas tengo que cumplir en una piscina municipal?"])
    thread_id: str | None = Field(None, max_length=64,
                                  description="Hilo de la conversación. Si no llega, se crea uno nuevo.")
    auto_aprobar: bool = Field(True, description="Si el turno queda en HITL, la API aprueba el plan sola.")
    imagen_demo: bool = Field(False, description="Adjunta assets/imagen_demo.png (tool multimodal).")


class AskOut(BaseModel):
    respuesta: str
    thread_id: str
    done: bool
    pendiente_hitl: bool
    plan: list[str] = []
    tools: list[str] = Field([], description="Tools ejecutadas en el turno.")
    error: str | None = None


class ApproveIn(BaseModel):
    thread_id: str = Field(..., min_length=1, max_length=64)
    aprobado: bool = Field(..., description="true aprueba el plan, false lo rechaza.")
    comentario: str = Field("", max_length=300)


class MessageOut(BaseModel):
    role: Literal["user", "assistant"]
    content: str
    turno: int
    created_at: datetime


class HealthOut(BaseModel):
    status: Literal["ok", "degraded"]
    storage: str
    database: Literal["ok", "error"]
    version: str
