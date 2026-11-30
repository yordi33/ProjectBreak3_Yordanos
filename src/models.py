"""Modelo de datos del historial (SQLModel → PostgreSQL).

Conversation 1 ── N Message, unidas por thread_id. Solo se guardan turnos cerrados (done=True):
el mensaje del usuario y la respuesta del agente con el plan aprobado.
"""
from __future__ import annotations

from datetime import datetime, timezone

from sqlmodel import Field, SQLModel


def ahora() -> datetime:
    return datetime.now(timezone.utc)


class Conversation(SQLModel, table=True):
    thread_id: str = Field(primary_key=True, max_length=64)
    created_at: datetime = Field(default_factory=ahora)
    updated_at: datetime = Field(default_factory=ahora)


class Message(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    thread_id: str = Field(foreign_key="conversation.thread_id", index=True, max_length=64)
    role: str = Field(max_length=16)  # "user" | "assistant"
    content: str
    turno: int = 0
    created_at: datetime = Field(default_factory=ahora, index=True)
