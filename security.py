"""Seguridad de las rutas protegidas: API key en la query (probable desde Swagger)."""
from __future__ import annotations

import secrets

from fastapi import HTTPException, Security, status
from fastapi.security import APIKeyQuery

import config

api_key_query = APIKeyQuery(name="api_key", auto_error=False,
                            description="Clave de la API (variable API_KEY del servicio).")


def verificar_api_key(api_key: str | None = Security(api_key_query)) -> None:
    if not config.API_KEY:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "El servicio no tiene API_KEY configurada.")
    if not api_key or not secrets.compare_digest(api_key, config.API_KEY):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "API key ausente o incorrecta.")
