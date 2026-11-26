"""Embeddings por lotes: modelo local (fastembed) o Gemini con reintento ante cuota (429)."""
from __future__ import annotations

import os
import re
import time
from functools import lru_cache
from pathlib import Path

import joblib

from config import EMBED_BATCH_SIZE, EMBEDDING_MODEL, EMBEDDING_PROVIDER, EMBEDDINGS_FILE, MODELOS_DIR
from gemini_auth import get_client
from rag.chunk import cargar_chunks


@lru_cache(maxsize=1)
def _modelo_local():
    os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
    from fastembed import TextEmbedding

    return TextEmbedding(EMBEDDING_MODEL, cache_dir=str(MODELOS_DIR))


# ------------------------------------------------------------------ embeddings de preguntas (PB3)
# El servicio en Render tiene 512 MB. Cargado con fastembed, el modelo sube la RAM ~600 MB
# (optimizaciones de grafo de ONNX Runtime + tokenizer.json de 250k piezas ≈ 280 MB). Para las
# preguntas se usa el MISMO modelo y el MISMO pooling, pero:
#   - pesos en un fichero aparte que ONNX Runtime mapea en memoria (solo se cargan las filas del
#     vocabulario que se usan) y sin optimizaciones ni arena → ~55 MB;
#   - el tokenizador SentencePiece original del modelo (~50 MB), que da los mismos ids.
# Se prepara en el build (preparar_modelo_consultas) y el vector coincide con el de fastembed.
CONSULTA_DIR = MODELOS_DIR / "consulta"
CONSULTA_ONNX = CONSULTA_DIR / "modelo.onnx"
CONSULTA_SPM = CONSULTA_DIR / "sentencepiece.bpe.model"
MAX_TOKENS = 128  # truncado de fastembed para este modelo (tokenizer_config.json: max_length)


def _onnx_de_fastembed() -> Path | None:
    import glob

    carpeta = "models--" + EMBEDDING_MODEL.replace("sentence-transformers/", "Qdrant/").replace("/", "--")
    ficheros = sorted(glob.glob(str(MODELOS_DIR / f"{carpeta}*" / "snapshots" / "*" / "*.onnx")))
    return Path(ficheros[0]) if ficheros else None


def preparar_modelo_consultas() -> None:
    """Copia el ONNX de fastembed con los pesos en un fichero externo y descarga el SentencePiece."""
    import onnx
    from huggingface_hub import hf_hub_download

    origen = _onnx_de_fastembed()
    if origen is None:
        _modelo_local()  # descarga el modelo
        origen = _onnx_de_fastembed()
    CONSULTA_DIR.mkdir(parents=True, exist_ok=True)
    onnx.save_model(onnx.load(str(origen)), str(CONSULTA_ONNX), save_as_external_data=True,
                    all_tensors_to_one_file=True, location="modelo.weights", size_threshold=1024)
    spm_descargado = hf_hub_download(EMBEDDING_MODEL, "sentencepiece.bpe.model", cache_dir=str(MODELOS_DIR))
    CONSULTA_SPM.write_bytes(Path(spm_descargado).read_bytes())
    print(f"Modelo ligero para preguntas preparado en {CONSULTA_DIR}")


@lru_cache(maxsize=1)
def _sesion_consultas():
    if not (CONSULTA_ONNX.exists() and CONSULTA_SPM.exists()):
        return None  # sin preparar: se usa fastembed
    import onnxruntime as ort
    import sentencepiece as spm

    opciones = ort.SessionOptions()
    opciones.graph_optimization_level = ort.GraphOptimizationLevel.ORT_DISABLE_ALL
    opciones.enable_cpu_mem_arena = False
    opciones.enable_mem_pattern = False
    opciones.intra_op_num_threads = 1
    sesion = ort.InferenceSession(str(CONSULTA_ONNX), opciones, providers=["CPUExecutionProvider"])
    return sesion, spm.SentencePieceProcessor(model_file=str(CONSULTA_SPM))


def _ids_xlmr(tokenizer, texto: str) -> list[int]:
    """SentencePiece → ids de XLM-R: <s>=0, </s>=2, <unk>=3 y el resto desplazado +1 (fairseq)."""
    piezas = [(i + 1) if i != 0 else 3 for i in tokenizer.encode(texto)]
    return [0] + piezas[: MAX_TOKENS - 2] + [2]


def _embed_consulta_local(texto: str) -> list[float] | None:
    import numpy as np

    cargado = _sesion_consultas()
    if cargado is None:
        return None
    sesion, tokenizer = cargado
    ids = np.array([_ids_xlmr(tokenizer, texto)], dtype=np.int64)
    mascara = np.ones_like(ids)
    entradas = {"input_ids": ids, "attention_mask": mascara}
    if "token_type_ids" in {i.name for i in sesion.get_inputs()}:
        entradas["token_type_ids"] = np.zeros_like(ids)
    salida = sesion.run(None, entradas)[0]
    return (salida[0].astype(np.float32).mean(axis=0)).tolist()  # mean pooling (sin padding)


def _embed_lote(textos: list[str], task_type: str) -> list[list[float]]:
    if EMBEDDING_PROVIDER == "local":
        return [v.tolist() for v in _modelo_local().embed(textos)]
    client = get_client()
    for intento in range(8):
        try:
            r = client.models.embed_content(
                model=EMBEDDING_MODEL, contents=textos, config={"task_type": task_type}
            )
            return [list(e.values) for e in r.embeddings]
        except Exception as e:  # noqa: BLE001
            msg = str(e)
            transitorio = any(t in msg for t in ("429", "503", "RESOURCE_EXHAUSTED", "10053", "10054", "timed out"))
            if not transitorio and not isinstance(e, (ConnectionError, OSError)) and "Connect" not in type(e).__name__:
                raise
            m = re.search(r"retry in (\d+(?:\.\d+)?)s", msg) or re.search(r"'retryDelay': '(\d+)s'", msg)
            espera = float(m.group(1)) + 1 if m else 15 * (intento + 1)
            print(f"  cuota/servicio ocupado, espero {espera:.0f}s…", flush=True)
            time.sleep(espera)
    raise RuntimeError("No se pudieron generar embeddings tras varios reintentos")


def embed_textos(textos: list[str]) -> list[list[float]]:
    vectores: list[list[float]] = []
    for i in range(0, len(textos), EMBED_BATCH_SIZE):
        vectores.extend(_embed_lote(textos[i : i + EMBED_BATCH_SIZE], "RETRIEVAL_DOCUMENT"))
    return vectores


def embed_pregunta(pregunta: str) -> list[float]:
    if EMBEDDING_PROVIDER == "local":
        vector = _embed_consulta_local(pregunta.strip())
        if vector is not None:
            return vector
    return _embed_lote([pregunta.strip()], "RETRIEVAL_QUERY")[0]


def ejecutar_embeddings() -> list[dict]:
    """Embebe todos los chunks y los guarda en output/embeddings.joblib (reanudable)."""
    chunks = cargar_chunks()
    previos: dict[str, list[float]] = {}
    if EMBEDDINGS_FILE.exists():  # reaprovecha vectores ya calculados (mismo texto y modelo)
        data = joblib.load(EMBEDDINGS_FILE)
        if data.get("embedding_model") == EMBEDDING_MODEL:
            previos = {it["text"]: it["vector"] for it in data["items"]}
    pendientes = [c["text"] for c in chunks if c["text"] not in previos]
    print(f"Chunks: {len(chunks)} · ya embebidos: {len(chunks) - len(pendientes)} · pendientes: {len(pendientes)}")
    for i in range(0, len(pendientes), EMBED_BATCH_SIZE):
        bloque = pendientes[i : i + EMBED_BATCH_SIZE]
        previos.update(zip(bloque, embed_textos(bloque)))
        print(f"  progreso {len(chunks) - len(pendientes) + i + len(bloque)}/{len(chunks)}", flush=True)
        _guardar(chunks, previos)  # checkpoint parcial por si se corta
    items = _guardar(chunks, previos)
    print(f"Embeddings guardados en {EMBEDDINGS_FILE} ({len(items)} vectores)")
    return items


def _guardar(chunks: list[dict], vectores: dict[str, list[float]]) -> list[dict]:
    items = [
        {"text": c["text"], "metadata": c["metadata"], "vector": vectores[c["text"]]}
        for c in chunks
        if c["text"] in vectores
    ]
    EMBEDDINGS_FILE.parent.mkdir(parents=True, exist_ok=True)
    joblib.dump({"embedding_model": EMBEDDING_MODEL, "items": items}, EMBEDDINGS_FILE, compress=3)
    return items
