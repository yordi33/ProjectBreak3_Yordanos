"""Capa de servicio: une la API HTTP con el agente del PB2 sin reescribir el grafo.

    ejecutar_turno(...)    → procesar_turno (+ aprobar_plan si auto_aprobar)
    ejecutar_decision(...) → aprobar_plan (HITL)

El estado del grafo vive en el checkpointer (MemorySaver) por thread_id; aquí solo se crea un
EstadoProducto con ese thread_id y el agente lo sincroniza con el snapshot.
"""
from __future__ import annotations

import threading
from collections import defaultdict

from config import IMAGEN_DEMO
from src.agent import aprobar_plan, procesar_turno
from src.state import EstadoProducto, nuevo_thread_id

# Un candado por hilo: dos peticiones al mismo thread_id no ejecutan el grafo a la vez.
_LOCKS: defaultdict[str, threading.Lock] = defaultdict(threading.Lock)


def _tools_del_turno(estado: EstadoProducto) -> list[str]:
    return [t["tool"] for t in estado.trazas if t.get("turno") == estado.turnos]


def _salida(estado: EstadoProducto) -> dict:
    return {
        "respuesta": "" if estado.error and not estado.ultima_respuesta else estado.ultima_respuesta,
        "thread_id": estado.thread_id,
        "done": estado.done,
        "pendiente_hitl": estado.hitl_pendiente,
        "plan": estado.ultimo_plan,
        "tools": _tools_del_turno(estado),
        "error": estado.error or None,
    }


def ejecutar_turno(pregunta: str, thread_id: str | None, auto_aprobar: bool = True,
                   imagen_demo: bool = False) -> dict:
    estado = EstadoProducto(thread_id=thread_id or nuevo_thread_id())
    with _LOCKS[estado.thread_id]:
        procesar_turno(estado, pregunta, imagen=str(IMAGEN_DEMO) if imagen_demo else None)
        if auto_aprobar and estado.hitl_pendiente and not estado.error:
            aprobar_plan(estado, True, "auto_aprobar=true (API)")
    return _salida(estado)


def ejecutar_decision(thread_id: str, aprobado: bool, comentario: str = "") -> dict:
    estado = EstadoProducto(thread_id=thread_id)
    with _LOCKS[thread_id]:
        aprobar_plan(estado, aprobado, comentario)
    return _salida(estado)
