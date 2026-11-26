"""API HTTP: contrato, códigos (401/422/429/503/504), HITL e historial.

Sin red ni cuota: el LLM es el falso de conftest y la base de datos es una SQLite temporal
(en local y en Render el servicio usa PostgreSQL; aquí solo se comprueba el comportamiento).
"""
import time

import pytest
from fastapi.testclient import TestClient

import config
import security
import src.service
from src import db

CLAVE = "clave-de-test"


@pytest.fixture
def cliente(tmp_path, monkeypatch, llm_falso):
    monkeypatch.setattr(config, "DATABASE_URL", f"sqlite:///{tmp_path / 'historial.db'}")
    monkeypatch.setattr(config, "API_KEY", CLAVE)
    monkeypatch.setattr(config, "RATE_LIMIT_PER_MINUTE", 1000)
    monkeypatch.setattr(config, "ASK_TIMEOUT_SECONDS", 30)
    db.get_engine.cache_clear()
    security.reiniciar_rate_limit()
    from app import app

    with TestClient(app) as c:
        yield c
    db.get_engine.cache_clear()


def _ask(c, **body):
    return c.post(f"/ask?api_key={CLAVE}", json={"pregunta": "¿Qué hora es?", **body})


def test_health_y_docs_son_publicos(cliente):
    h = cliente.get("/health")
    assert h.status_code == 200
    assert h.json()["database"] == "ok" and h.json()["storage"] == "sqlite"
    assert cliente.get("/docs").status_code == 200
    rutas = cliente.get("/openapi.json").json()["paths"]
    assert {"/health", "/ask", "/approve", "/threads/{thread_id}/messages"} <= set(rutas)


@pytest.mark.parametrize("query", ["", "?api_key=incorrecta"])
def test_ruta_protegida_sin_clave_o_incorrecta_da_401(cliente, query):
    assert cliente.post(f"/ask{query}", json={"pregunta": "hola"}).status_code == 401
    assert cliente.get(f"/threads/x/messages{query}").status_code == 401


def test_servicio_sin_api_key_configurada_da_503(cliente, monkeypatch):
    monkeypatch.setattr(config, "API_KEY", "")
    assert _ask(cliente).status_code == 503


@pytest.mark.parametrize("body", [{}, {"pregunta": ""}, {"pregunta": "x" * 501}, {"pregunta": "hola", "auto_aprobar": "quizá"}])
def test_body_invalido_da_422(cliente, body):
    assert cliente.post(f"/ask?api_key={CLAVE}", json=body).status_code == 422


def test_ask_con_auto_aprobar_cierra_el_turno_y_lo_guarda(cliente):
    r = _ask(cliente)
    assert r.status_code == 200
    datos = r.json()
    assert datos["done"] is True and datos["pendiente_hitl"] is False
    assert datos["tools"] == ["hora_actual"]  # la tool real del agente se ejecutó
    mensajes = cliente.get(f"/threads/{datos['thread_id']}/messages?api_key={CLAVE}").json()
    assert [m["role"] for m in mensajes] == ["user", "assistant"]
    assert mensajes[0]["content"] == "¿Qué hora es?"


def test_hitl_manual_aprobar(cliente):
    datos = _ask(cliente, auto_aprobar=False).json()
    assert datos["pendiente_hitl"] is True and datos["done"] is False
    hilo = datos["thread_id"]
    assert cliente.get(f"/threads/{hilo}/messages?api_key={CLAVE}").json() == []  # aún no está cerrado
    # mientras hay un plan pendiente no se aceptan pedidos nuevos
    assert "pendiente" in _ask(cliente, thread_id=hilo).json()["error"]
    aprobado = cliente.post(f"/approve?api_key={CLAVE}", json={"thread_id": hilo, "aprobado": True}).json()
    assert aprobado["done"] is True and aprobado["pendiente_hitl"] is False
    assert len(cliente.get(f"/threads/{hilo}/messages?api_key={CLAVE}").json()) == 2


def test_hitl_manual_rechazar_no_guarda_el_turno(cliente):
    hilo = _ask(cliente, auto_aprobar=False).json()["thread_id"]
    rechazado = cliente.post(f"/approve?api_key={CLAVE}", json={"thread_id": hilo, "aprobado": False}).json()
    assert rechazado["done"] is False and rechazado["pendiente_hitl"] is False and rechazado["plan"] == []
    assert cliente.get(f"/threads/{hilo}/messages?api_key={CLAVE}").json() == []


def test_approve_sin_plan_pendiente_devuelve_error_de_negocio(cliente):
    r = cliente.post(f"/approve?api_key={CLAVE}", json={"thread_id": "infosport-nadie", "aprobado": True})
    assert r.status_code == 200 and "No hay ningún plan" in r.json()["error"]


def test_dos_hilos_no_mezclan_mensajes(cliente):
    a = _ask(cliente, pregunta="pregunta A").json()["thread_id"]
    b = _ask(cliente, pregunta="pregunta B").json()["thread_id"]
    assert a != b
    msg_a = cliente.get(f"/threads/{a}/messages?api_key={CLAVE}").json()
    msg_b = cliente.get(f"/threads/{b}/messages?api_key={CLAVE}").json()
    assert msg_a[0]["content"] == "pregunta A" and msg_b[0]["content"] == "pregunta B"


def test_el_historial_sobrevive_a_un_reinicio(cliente, monkeypatch):
    hilo = _ask(cliente).json()["thread_id"]
    db.get_engine.cache_clear()  # nuevo engine = como un proceso nuevo contra la misma base
    monkeypatch.setattr(src.service, "_LOCKS", type(src.service._LOCKS)(src.service._LOCKS.default_factory))
    assert len(cliente.get(f"/threads/{hilo}/messages?api_key={CLAVE}").json()) == 2


def test_rate_limit_da_429(cliente, monkeypatch):
    monkeypatch.setattr(config, "RATE_LIMIT_PER_MINUTE", 3)
    security.reiniciar_rate_limit()
    codigos = [cliente.get(f"/threads/x/messages?api_key={CLAVE}").status_code for _ in range(4)]
    assert codigos == [200, 200, 200, 429]


def test_timeout_da_504(cliente, monkeypatch):
    monkeypatch.setattr(config, "ASK_TIMEOUT_SECONDS", 0.2)
    monkeypatch.setattr("app.ejecutar_turno", lambda *a: time.sleep(1) or {})
    assert _ask(cliente).status_code == 504


def test_el_log_no_contiene_la_api_key(cliente, caplog):
    import logging

    logger = logging.getLogger("infosport.api")
    logger.propagate = True
    try:
        with caplog.at_level(logging.INFO, logger="infosport.api"):
            cliente.get(f"/threads/hilo-log/messages?api_key={CLAVE}")
    finally:
        logger.propagate = False
    lineas = [r.getMessage() for r in caplog.records if r.name == "infosport.api"]
    assert any("thread_id=hilo-log" in l and "duration_ms=" in l and "status=200" in l for l in lineas)
    assert all(CLAVE not in l for l in lineas)
