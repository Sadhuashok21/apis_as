import json
import os
from pathlib import Path
from typing import Optional

import faiss
import numpy as np
from django.conf import settings

from .models import EmbeddingRecord, KnowledgeChunk

FAISS_DIR = Path(os.getenv("SKILTRIX_FAISS_DIR", str(Path(settings.BASE_DIR) / "skiltrix_faiss")))
INDEX_PATH = FAISS_DIR / "chunks.index"
META_PATH = FAISS_DIR / "chunks_meta.json"

_CACHED_INDEX: Optional[faiss.Index] = None
_CACHED_IDS: list[int] = []


def _ensure_dir() -> None:
    FAISS_DIR.mkdir(parents=True, exist_ok=True)


def invalidate_faiss_cache() -> None:
    global _CACHED_INDEX, _CACHED_IDS
    _CACHED_INDEX = None
    _CACHED_IDS = []


def rebuild_faiss_index_from_mysql(model_name: str = "") -> dict[str, int]:
    """
    Rebuild the local FAISS IndexFlatIP completely from MySQL EmbeddingRecord + KnowledgeChunk.
    MySQL remains the single source of truth.
    """
    global _CACHED_INDEX, _CACHED_IDS
    _ensure_dir()

    qs = (
        EmbeddingRecord.objects.select_related("chunk", "chunk__page")
        .filter(status="ready", dimension__gt=0, chunk__is_active=True, chunk__page__is_active=True)
        .order_by("chunk_id")
    )
    if model_name:
        qs = qs.filter(model_name=model_name)

    chunk_ids: list[int] = []
    vectors: list[list[float]] = []
    dim = 0

    for rec in qs.iterator(chunk_size=1000):
        vec = rec.vector_json
        if not isinstance(vec, list) or not vec:
            continue
        if dim == 0:
            dim = len(vec)
        if len(vec) != dim:
            continue
        chunk_ids.append(rec.chunk_id)
        vectors.append(vec)

    if not vectors or dim <= 0:
        if INDEX_PATH.exists():
            INDEX_PATH.unlink()
        if META_PATH.exists():
            META_PATH.unlink()
        invalidate_faiss_cache()
        return {"indexed_vectors": 0, "dimension": 0}

    mat = np.asarray(vectors, dtype=np.float32)
    faiss.normalize_L2(mat)
    index = faiss.IndexFlatIP(dim)
    index.add(mat)

    faiss.write_index(index, str(INDEX_PATH))
    META_PATH.write_text(json.dumps({"chunk_ids": chunk_ids, "dimension": dim}), encoding="utf-8")

    _CACHED_INDEX = index
    _CACHED_IDS = chunk_ids
    return {"indexed_vectors": len(chunk_ids), "dimension": dim}


def load_faiss_index() -> tuple[Optional[faiss.Index], list[int]]:
    global _CACHED_INDEX, _CACHED_IDS
    if _CACHED_INDEX is not None and _CACHED_IDS:
        return _CACHED_INDEX, _CACHED_IDS
    if not INDEX_PATH.is_file() or not META_PATH.is_file():
        return None, []
    try:
        index = faiss.read_index(str(INDEX_PATH))
        meta = json.loads(META_PATH.read_text(encoding="utf-8"))
        ids = [int(x) for x in meta.get("chunk_ids", [])]
        if index.ntotal != len(ids):
            return None, []
        _CACHED_INDEX = index
        _CACHED_IDS = ids
        return _CACHED_INDEX, _CACHED_IDS
    except Exception:
        return None, []


def search_faiss(query_vector: list[float], top_k: int = 50) -> list[tuple[int, float]]:
    """
    Search the local FAISS index using cosine similarity (IndexFlatIP on L2-normalized vectors).
    Returns list of (chunk_pk, similarity_score).
    """
    if not query_vector:
        return []
    index, chunk_ids = load_faiss_index()
    if index is None or not chunk_ids:
        return []
    q = np.asarray([query_vector], dtype=np.float32)
    if q.shape[1] != index.d:
        return []
    faiss.normalize_L2(q)
    k = min(max(1, top_k), len(chunk_ids))
    scores, indices = index.search(q, k)
    results: list[tuple[int, float]] = []
    for score, idx in zip(scores[0], indices[0]):
        if idx < 0 or idx >= len(chunk_ids):
            continue
        results.append((chunk_ids[idx], float(score)))
    return results
