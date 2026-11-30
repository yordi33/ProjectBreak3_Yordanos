"""Front de InfoSport Agente: cliente HTTP de la API (no importa el grafo ni ejecuta tools).

Muestra el estado de GET /health, un chat con POST /ask, el historial leído de
GET /threads/{thread_id}/messages (PostgreSQL) y la decisión humana con POST /approve.

Variables (front/.env o .env de la raíz):
    API_BASE_URL   URL de la API (en la demo, la de Render: https://<servicio>.onrender.com)
    API_KEY        clave de la API
Ejecutar:  streamlit run front/streamlit_app.py
"""
from __future__ import annotations

import os
import uuid
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

try:  # certificados del sistema: evita CERTIFICATE_VERIFY_FAILED con antivirus que inspeccionan HTTPS
    import truststore

    truststore.inject_into_ssl()
except ImportError:
    pass

import requests
import streamlit as st
from dotenv import load_dotenv

RAIZ = Path(__file__).resolve().parent
load_dotenv(RAIZ / ".env")
load_dotenv(RAIZ.parent / ".env")

API_BASE_URL = os.getenv("API_BASE_URL", "http://127.0.0.1:8000").rstrip("/")
API_KEY = os.getenv("API_KEY", "")
TIMEOUT_S = 330  # algo más que ASK_TIMEOUT_SECONDS del servicio (300 s)

st.set_page_config(page_title="InfoSport Agente", page_icon="🏟️", layout="centered")


# ------------------------------------------------------------------ cliente HTTP

class ErrorAPI(Exception):
    pass


_MENSAJES_ERROR = {
    401: "API key ausente o incorrecta: revisa API_KEY en el .env del front.",
    429: "Demasiadas peticiones por minuto: espera unos segundos.",
    503: "El servicio no está disponible (¿falta API_KEY en el servidor o la base de datos está caída?).",
    504: "El agente tardó más que ASK_TIMEOUT_SECONDS: prueba otra vez o simplifica la pregunta.",
}


def llamar(metodo: str, ruta: str, **kwargs):
    params = {"api_key": API_KEY} if ruta != "/health" else {}
    try:
        r = requests.request(metodo, f"{API_BASE_URL}{ruta}", params=params, timeout=TIMEOUT_S, **kwargs)
    except requests.RequestException as e:
        raise ErrorAPI(f"No se pudo conectar con {API_BASE_URL} ({type(e).__name__}). "
                       "Si es Render gratis, el servicio puede estar arrancando: espera un minuto.") from e
    if r.status_code >= 400:
        detalle = _MENSAJES_ERROR.get(r.status_code) or r.text[:300]
        raise ErrorAPI(f"HTTP {r.status_code}: {detalle}")
    return r.json()


def hora_local(iso: str) -> str:
    """La API guarda en UTC; se muestra en hora de Madrid."""
    try:
        t = datetime.fromisoformat(iso.replace("Z", "+00:00"))
        t = t if t.tzinfo else t.replace(tzinfo=timezone.utc)
        return t.astimezone(ZoneInfo("Europe/Madrid")).strftime("%d/%m/%Y %H:%M:%S")
    except (ValueError, KeyError):
        return iso


def nuevo_thread_id() -> str:
    return f"infosport-{uuid.uuid4().hex[:8]}"


def nueva_conversacion() -> None:
    st.session_state.thread_id = nuevo_thread_id()
    st.session_state.pendiente = None  # turno en HITL: {"respuesta", "plan", "pregunta"}
    st.session_state.aviso = None


if "thread_id" not in st.session_state:
    nueva_conversacion()

# ------------------------------------------------------------------ barra lateral

with st.sidebar:
    st.header("InfoSport Agente")
    st.caption(f"API: `{API_BASE_URL}`")
    try:
        salud = llamar("GET", "/health")
        st.success(f"Servicio vivo · almacenamiento: **{salud['storage']}** · BD: {salud['database']}")
    except ErrorAPI as e:
        st.error(f"/health no responde. {e}")
    if not API_KEY:
        st.warning("Falta API_KEY en el .env del front.")

    st.subheader("Conversación")
    st.code(st.session_state.thread_id, language=None)
    if st.button("🆕 Nueva conversación", use_container_width=True):
        nueva_conversacion()
        st.rerun()

    st.subheader("Opciones del turno")
    imagen_demo = st.checkbox("Adjuntar el cartel de ejemplo (multimodal)", value=False,
                              help="Envía imagen_demo=true: el agente lee assets/imagen_demo.png del servidor.")
    st.caption("Cada respuesta llega con un plan que apruebas o rechazas tú (auto_aprobar=false).")

# ------------------------------------------------------------------ chat

st.title("🏟️ InfoSport Agente")
st.caption("Deporte municipal de Madrid · agente LangGraph + RAG publicado como API")

if st.session_state.aviso:
    st.info(st.session_state.aviso)
    st.session_state.aviso = None

try:
    historial = llamar("GET", f"/threads/{st.session_state.thread_id}/messages")
except ErrorAPI as e:
    historial = []
    st.error(f"No se pudo leer el historial. {e}")

if not historial and not st.session_state.pendiente:
    with st.chat_message("assistant"):
        st.markdown("Hola, soy **InfoSport Agente**. Pregúntame por normas de las instalaciones deportivas "
                    "municipales de Madrid, clasificaciones y partidos de los Juegos Deportivos Municipales, "
                    "polideportivos o el tiempo. Antes de cerrar te propondré un plan para que lo apruebes.")

for m in historial:  # historial que sale de PostgreSQL vía la API
    with st.chat_message(m["role"]):
        st.markdown(m["content"])
        st.caption(f"turno {m['turno']} · {hora_local(m['created_at'])} · guardado en la base de datos")

pendiente = st.session_state.pendiente
if pendiente:
    with st.chat_message("user"):
        st.markdown(pendiente["pregunta"])
    with st.chat_message("assistant"):
        st.markdown(pendiente["respuesta"])
        if pendiente["tools"]:
            st.caption("Tools usadas: " + ", ".join(pendiente["tools"]))
        st.markdown("**Plan propuesto:**\n" + "\n".join(f"- {p}" for p in pendiente["plan"]))
        st.warning("Plan pendiente de tu decisión (HITL)")
        comentario = st.text_input("Comentario (opcional)")
        c1, c2 = st.columns(2)
        decision = None
        if c1.button("✅ Aprobar", use_container_width=True, type="primary"):
            decision = True
        if c2.button("❌ Rechazar", use_container_width=True):
            decision = False
        if decision is not None:
            try:
                with st.spinner("Enviando la decisión a POST /approve…"):
                    r = llamar("POST", "/approve", json={"thread_id": st.session_state.thread_id,
                                                         "aprobado": decision, "comentario": comentario})
                st.session_state.pendiente = None
                st.session_state.aviso = (r["error"] if r.get("error") else
                                          "✅ Plan aprobado: el turno se ha guardado en el historial (done=true)."
                                          if decision else
                                          "❌ Plan rechazado: no se guarda en el historial. Puedes hacer otra pregunta.")
            except ErrorAPI as e:
                st.session_state.aviso = f"⚠️ {e}"
            st.rerun()

pregunta = st.chat_input("Aprueba o rechaza el plan primero" if pendiente else "Tu pregunta…",
                         disabled=bool(pendiente))
if pregunta:
    with st.chat_message("user"):
        st.markdown(pregunta)
    with st.chat_message("assistant"):
        with st.spinner("El agente está trabajando (POST /ask)…"):
            try:
                r = llamar("POST", "/ask", json={"pregunta": pregunta, "thread_id": st.session_state.thread_id,
                                                 "auto_aprobar": False, "imagen_demo": imagen_demo})
            except ErrorAPI as e:
                r = {"error": str(e)}
    if r.get("error"):
        st.session_state.aviso = f"⚠️ {r['error']}"
    elif r.get("pendiente_hitl"):
        st.session_state.pendiente = {"pregunta": pregunta, "respuesta": r["respuesta"],
                                      "plan": r["plan"], "tools": r.get("tools", [])}
    st.rerun()
