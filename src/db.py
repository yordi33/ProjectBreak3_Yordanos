"""Conexión a la base de datos del historial (PostgreSQL en local y en Render).

DATABASE_URL sale del entorno y config.py la normaliza (postgres:// → postgresql+psycopg://).
"""
from __future__ import annotations

from functools import lru_cache

from sqlalchemy import text
from sqlalchemy.engine import Engine
from sqlmodel import Session, SQLModel, create_engine, select

import config
from src.models import Conversation, Message, ahora


@lru_cache(maxsize=1)
def get_engine() -> Engine:
    if not config.DATABASE_URL:
        raise RuntimeError("Falta DATABASE_URL (copia .env.example a .env y apunta a tu PostgreSQL)")
    # pool_pre_ping: Render cierra conexiones inactivas; así se detectan antes de usarlas
    return create_engine(config.DATABASE_URL, pool_pre_ping=True)


def init_db() -> None:
    SQLModel.metadata.create_all(get_engine())


def storage() -> str:
    return get_engine().dialect.name  # "postgresql"


def ping() -> bool:
    try:
        with get_engine().connect() as conn:
            conn.execute(text("SELECT 1"))
        return True
    except Exception:  # noqa: BLE001 - /health informa del fallo sin romperse
        return False


def asegurar_conversacion(thread_id: str) -> None:
    with Session(get_engine()) as s:
        if s.get(Conversation, thread_id) is None:
            s.add(Conversation(thread_id=thread_id))
            s.commit()


def guardar_turno(thread_id: str, turno: int, pregunta: str, respuesta: str) -> None:
    """Guarda user + assistant de un turno cerrado en una sola transacción."""
    with Session(get_engine()) as s:
        conv = s.get(Conversation, thread_id) or Conversation(thread_id=thread_id)
        conv.updated_at = ahora()
        s.add(conv)
        s.add(Message(thread_id=thread_id, role="user", content=pregunta, turno=turno))
        s.add(Message(thread_id=thread_id, role="assistant", content=respuesta, turno=turno))
        s.commit()


def listar_mensajes(thread_id: str) -> list[Message]:
    with Session(get_engine()) as s:
        consulta = select(Message).where(Message.thread_id == thread_id).order_by(Message.created_at, Message.id)
        return list(s.exec(consulta).all())
