"""Genera certs/ca_bundle.pem con los certificados raíz de Windows (solo para desarrollo local).

Hace falta cuando un antivirus (p. ej. Avast) inspecciona el HTTPS: pip, Hugging Face y Gemini
dentro de Docker no reconocen su certificado y fallan con CERTIFICATE_VERIFY_FAILED.
En Render y en GitHub Actions no hace falta.

    python scripts/ca_bundle_windows.py
    docker build --secret id=ca,src=certs/ca_bundle.pem -t infosport-api .
"""
from __future__ import annotations

import ssl
import sys
from pathlib import Path

import certifi

DESTINO = Path(__file__).resolve().parents[1] / "certs" / "ca_bundle.pem"


def main() -> None:
    if not hasattr(ssl, "enum_certificates"):
        sys.exit("Este script solo funciona en Windows.")
    pems = [Path(certifi.where()).read_text(encoding="utf-8")]
    for almacen in ("ROOT", "CA"):
        for cert, codificacion, _ in ssl.enum_certificates(almacen):
            if codificacion == "x509_asn":
                pems.append(ssl.DER_cert_to_PEM_cert(cert))
    DESTINO.parent.mkdir(exist_ok=True)
    DESTINO.write_text("\n".join(pems), encoding="utf-8")
    print(f"{DESTINO} creado ({len(pems) - 1} certificados de Windows añadidos a los de certifi)")


if __name__ == "__main__":
    main()
