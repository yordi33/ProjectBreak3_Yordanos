"""Seguridad de las rutas protegidas: API key, rate limit y logs sin secretos.

- API key en la query (`?api_key=...`), probable desde Swagger con Authorize → 401 / 503.
- Rate limit en memoria por cliente y minuto (ventana deslizante) → 429.
- Filtro de logs que tacha cualquier `api_key=...` por si algún log externo imprime la URL.
"""
from __future__ import annotations

import logging
import re
import secrets
import threading
import time
from collections import defaultdict, deque

from fastapi import HTTPException, Request, Security, status
from fastapi.security import APIKeyQuery

import config

api_key_query = APIKeyQuery(name="api_key", auto_error=False,
                            description="Clave de la API (variable API_KEY del servicio).")


def verificar_api_key(api_key: str | None = Security(api_key_query)) -> None:
    if not config.API_KEY:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "El servicio no tiene API_KEY configurada.")
    if not api_key or not secrets.compare_digest(api_key, config.API_KEY):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "API key ausente o incorrecta.")


# ------------------------------------------------------------------ rate limit

_VENTANA_S = 60.0
_PETICIONES: defaultdict[str, deque[float]] = defaultdict(deque)
_LOCK = threading.Lock()


def _cliente(request: Request) -> str:
    # Render pasa la IP real en X-Forwarded-For; en local, la IP del socket
    reenviada = request.headers.get("x-forwarded-for", "").split(",")[0].strip()
    return reenviada or (request.client.host if request.client else "desconocido")


def limitar_peticiones(request: Request) -> None:
    limite = config.RATE_LIMIT_PER_MINUTE
    if limite <= 0:
        return
    ahora = time.monotonic()
    with _LOCK:
        cola = _PETICIONES[_cliente(request)]
        while cola and ahora - cola[0] >= _VENTANA_S:
            cola.popleft()
        if len(cola) >= limite:
            espera = int(_VENTANA_S - (ahora - cola[0])) + 1
            raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS,
                                f"Más de {limite} peticiones por minuto. Prueba en {espera} s.",
                                headers={"Retry-After": str(espera)})
        cola.append(ahora)


def reiniciar_rate_limit() -> None:
    with _LOCK:
        _PETICIONES.clear()


# ------------------------------------------------------------------ logs

class TacharSecretos(logging.Filter):
    _PATRON = re.compile(r"(api_key=)[^&\s\"']+", re.IGNORECASE)

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            record.msg = self._PATRON.sub(r"\1***", record.msg)
        if record.args:
            record.args = tuple(self._PATRON.sub(r"\1***", a) if isinstance(a, str) else a
                                for a in (record.args if isinstance(record.args, tuple) else (record.args,)))
        return True


def configurar_logs() -> logging.Logger:
    logger = logging.getLogger("infosport.api")
    if not logger.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
        handler.addFilter(TacharSecretos())
        logger.addHandler(handler)
        logger.setLevel(logging.INFO)
        logger.propagate = False
    for nombre in ("uvicorn.access", "uvicorn.error"):
        logging.getLogger(nombre).addFilter(TacharSecretos())
    return logger
