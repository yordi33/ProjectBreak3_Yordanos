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
from src import db
from src.agent import aprobar_plan, get_graph, procesar_turno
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


def _texto_assistant(estado: EstadoProducto) -> str:
    plan = "\n".join(f"- {p}" for p in estado.ultimo_plan)
    return f"{estado.ultima_respuesta}\n\nPlan aprobado:\n{plan}" if plan else estado.ultima_respuesta


def _guardar_si_cerrado(estado: EstadoProducto) -> None:
    """Turno cerrado (done=True tras la aprobación) → user + assistant a PostgreSQL."""
    if not estado.done or estado.error:
        return
    valores = get_graph().get_state({"configurable": {"thread_id": estado.thread_id}}).values or {}
    db.guardar_turno(estado.thread_id, estado.turnos, valores.get("pedido", ""), _texto_assistant(estado))


def ejecutar_turno(pregunta: str, thread_id: str | None, auto_aprobar: bool = True,
                   imagen_demo: bool = False) -> dict:
    estado = EstadoProducto(thread_id=thread_id or nuevo_thread_id())
    with _LOCKS[estado.thread_id]:
        db.asegurar_conversacion(estado.thread_id)
        procesar_turno(estado, pregunta, imagen=str(IMAGEN_DEMO) if imagen_demo else None)
        if auto_aprobar and estado.hitl_pendiente and not estado.error:
            aprobar_plan(estado, True, "auto_aprobar=true (API)")
            _guardar_si_cerrado(estado)
    return _salida(estado)


def ejecutar_decision(thread_id: str, aprobado: bool, comentario: str = "") -> dict:
    estado = EstadoProducto(thread_id=thread_id)
    with _LOCKS[thread_id]:
        aprobar_plan(estado, aprobado, comentario)
        _guardar_si_cerrado(estado)
    return _salida(estado)
