import hashlib
import math
import os
import re
import time
from typing import Callable, Optional

import requests
import torch
import torch.nn.functional as F
from django.utils import timezone

from .models import EmbeddingRecord, IndexingJob, KnowledgeChunk
from .neural_engine import SNKERetrievalProjection, detect_hardware, get_checkpoint_path

_SNKE_TOKEN_RE = re.compile(r"[a-z0-9_+#]+")


def get_embedding_config() -> dict[str, str]:
    provider = os.getenv("SKILTRIX_EMBEDDING_PROVIDER", "").strip().lower()
    if not provider:
        provider = "snke_pytorch"
    model_name = os.getenv("SKILTRIX_EMBEDDING_MODEL", "").strip()
    if not model_name:
        if provider == "snke_pytorch":
            model_name = "snke-pytorch-384"
        elif provider == "sentence_transformers":
            model_name = "all-MiniLM-L6-v2"
        else:
            model_name = "snke-pytorch-384"
    return {
        "provider": provider,
        "model_name": model_name,
        "model_version": os.getenv("SKILTRIX_EMBEDDING_VERSION", "v1").strip(),
        "dimension": os.getenv("SKILTRIX_EMBEDDING_DIM", "384").strip(),
    }


def _hash_feature_idx_sign(feature: str, dim: int) -> tuple[int, float]:
    digest = hashlib.blake2b(feature.encode("utf-8"), digest_size=8).digest()
    val = int.from_bytes(digest, "little")
    idx = val % dim
    sign = 1.0 if ((val >> 32) & 1) == 0 else -1.0
    return idx, sign


def _embed_via_snke_pytorch(texts: list[str], dim: int = 384) -> list[list[float]]:
    """
    Self-hosted PyTorch dense semantic embedding using weighted word tokens,
    bigrams, and character trigrams projected into a normalized `dim`-d tensor.
    Applies trained SNKERetrievalProjection checkpoint if present.
    """
    if not texts:
        return []
    hw = detect_hardware()
    device = torch.device(hw.device)
    mat = torch.zeros((len(texts), dim), dtype=torch.float32, device=device)

    for row_idx, raw in enumerate(texts):
        tokens = _SNKE_TOKEN_RE.findall((raw or "").lower()[:6000])
        if not tokens:
            continue
        # Word unigrams (weight 1.5)
        for tok in tokens:
            idx, sign = _hash_feature_idx_sign(f"w:{tok}", dim)
            mat[row_idx, idx] += sign * 1.5
            # Character trigrams for morphological & typo resilience (weight 0.45)
            if len(tok) >= 3:
                padded = f"<{tok}>"
                for i in range(len(padded) - 2):
                    tri = padded[i : i + 3]
                    t_idx, t_sign = _hash_feature_idx_sign(f"c:{tri}", dim)
                    mat[row_idx, t_idx] += t_sign * 0.45
        # Word bigrams for phrase semantics (weight 1.2)
        for i in range(len(tokens) - 1):
            bg = f"{tokens[i]}_{tokens[i + 1]}"
            b_idx, b_sign = _hash_feature_idx_sign(f"b:{bg}", dim)
            mat[row_idx, b_idx] += b_sign * 1.2

    mat = F.normalize(mat, p=2, dim=-1)

    ckpt_path = get_checkpoint_path(f"snke_proj_{dim}.pt")
    if ckpt_path.is_file():
        try:
            proj = SNKERetrievalProjection(embed_dim=dim).to(device)
            proj.load_state_dict(torch.load(ckpt_path, map_location=device, weights_only=True))
            proj.eval()
            with torch.no_grad():
                mat = proj(mat)
        except Exception:
            pass

    return mat.detach().cpu().tolist()


def cosine_similarity(vec_a: list[float], vec_b: list[float]) -> float:
    if not vec_a or not vec_b or len(vec_a) != len(vec_b):
        return 0.0
    dot = sum(a * b for a, b in zip(vec_a, vec_b))
    norm_a = math.sqrt(sum(a * a for a in vec_a))
    norm_b = math.sqrt(sum(b * b for b in vec_b))
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    return dot / (norm_a * norm_b)


def _embed_via_gemini(texts: list[str], model_name: str, api_key: str, max_retries: int = 3) -> list[list[float]]:
    if not api_key:
        raise ValueError("GEMINI_API_KEY is not configured.")
    model_path = model_name if model_name.startswith("models/") else f"models/{model_name}"
    url = f"https://generativelanguage.googleapis.com/v1beta/{model_path}:batchEmbedContents?key={api_key}"
    payload = {
        "requests": [
            {
                "model": model_path,
                "content": {"parts": [{"text": t[:8000]}]},
            }
            for t in texts
        ]
    }
    for attempt in range(max_retries):
        resp = requests.post(url, json=payload, timeout=45)
        if resp.status_code == 200:
            data = resp.json()
            return [item["values"] for item in data.get("embeddings", [])]
        if resp.status_code in (429, 500, 502, 503, 504) and attempt < max_retries - 1:
            time.sleep(1.5 * (2 ** attempt))
            continue
        raise RuntimeError(f"Gemini embedding error {resp.status_code}: {resp.text[:300]}")
    return []


def _embed_via_ollama(texts: list[str], model_name: str, base_url: str) -> list[list[float]]:
    vectors: list[list[float]] = []
    # Try /api/embed (batch) first, fallback to /api/embeddings
    resp = requests.post(
        f"{base_url}/api/embed",
        json={"model": model_name, "input": texts},
        timeout=60,
    )
    if resp.status_code == 200 and "embeddings" in resp.json():
        return resp.json()["embeddings"]

    for t in texts:
        r2 = requests.post(
            f"{base_url}/api/embeddings",
            json={"model": model_name, "prompt": t[:8000]},
            timeout=60,
        )
        if r2.status_code != 200:
            raise RuntimeError(f"Ollama embedding error {r2.status_code}: {r2.text[:300]}")
        vectors.append(r2.json()["embedding"])
    return vectors


def _embed_via_sentence_transformers(texts: list[str], model_name: str) -> list[list[float]]:
    from sentence_transformers import SentenceTransformer  # type: ignore

    model = SentenceTransformer(model_name)
    vecs = model.encode(texts, normalize_embeddings=True)
    return [v.tolist() for v in vecs]


def generate_embeddings(
    texts: list[str],
    embed_fn: Optional[Callable[[list[str]], list[list[float]]]] = None,
) -> tuple[list[list[float]], str, str]:
    """
    Generate vector embeddings for a batch of texts.
    Returns (vectors, model_name, model_version).
    """
    cfg = get_embedding_config()
    if embed_fn is not None:
        return embed_fn(texts), cfg["model_name"], cfg["model_version"]

    provider = cfg["provider"]
    model_name = cfg["model_name"]
    if provider == "sentence_transformers":
        vecs = _embed_via_sentence_transformers(texts, model_name)
    else:
        dim = int(cfg.get("dimension", "384") or "384")
        vecs = _embed_via_snke_pytorch(texts, dim=dim)
    return vecs, model_name, cfg["model_version"]


def sync_to_pgvector(records: list[EmbeddingRecord], dimension: int) -> bool:
    """
    Optional PostgreSQL + pgvector sync when SKILTRIX_PGVECTOR_DSN is configured.
    Creates vector(<dimension>) schema dynamically without hardcoding dimensions.
    """
    dsn = os.getenv("SKILTRIX_PGVECTOR_DSN", "").strip()
    if not dsn or not records or dimension <= 0:
        return False
    try:
        import psycopg  # type: ignore

        with psycopg.connect(dsn) as conn:
            with conn.cursor() as cur:
                cur.execute("CREATE EXTENSION IF NOT EXISTS vector;")
                cur.execute(
                    f"""
                    CREATE TABLE IF NOT EXISTS skiltrix_pgvector_embeddings (
                        chunk_id VARCHAR(48) PRIMARY KEY,
                        page_id VARCHAR(40),
                        source_url TEXT,
                        category VARCHAR(120),
                        content_type VARCHAR(24),
                        programming_language VARCHAR(40),
                        model_name VARCHAR(120),
                        embedding vector({int(dimension)})
                    );
                    """
                )
                for rec in records:
                    vec_str = "[" + ",".join(str(x) for x in rec.vector_json) + "]"
                    cur.execute(
                        """
                        INSERT INTO skiltrix_pgvector_embeddings
                            (chunk_id, page_id, source_url, category, content_type, programming_language, model_name, embedding)
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s::vector)
                        ON CONFLICT (chunk_id) DO UPDATE SET
                            source_url = EXCLUDED.source_url,
                            category = EXCLUDED.category,
                            content_type = EXCLUDED.content_type,
                            programming_language = EXCLUDED.programming_language,
                            model_name = EXCLUDED.model_name,
                            embedding = EXCLUDED.embedding;
                        """,
                        (
                            rec.chunk.chunk_id,
                            rec.chunk.page.page_id,
                            rec.chunk.source_url,
                            rec.chunk.category,
                            rec.chunk.content_type,
                            rec.chunk.programming_language,
                            rec.model_name,
                            vec_str,
                        ),
                    )
            conn.commit()
        return True
    except Exception:
        return False


def index_knowledge_chunks(
    chunk_ids: Optional[list[str]] = None,
    batch_size: int = 256,
    force_reindex: bool = False,
    crawl_job=None,
    embed_fn: Optional[Callable[[list[str]], list[list[float]]]] = None,
) -> IndexingJob:
    """
    Generate and store embeddings incrementally for active KnowledgeChunk records.
    Skips chunks whose EmbeddingRecord already matches content_hash and model_name.
    """
    cfg = get_embedding_config()
    qs = KnowledgeChunk.objects.select_related("page").filter(is_active=True, page__is_active=True)
    if chunk_ids:
        qs = qs.filter(chunk_id__in=chunk_ids)

    chunks = list(qs.order_by("id"))
    job = IndexingJob.objects.create(
        crawl_job=crawl_job,
        status="running",
        embedding_model=cfg["model_name"],
        total_chunks=len(chunks),
    )

    existing_map = {
        rec["chunk_id"]: rec
        for rec in EmbeddingRecord.objects.filter(chunk_id__in=[c.id for c in chunks]).values(
            "chunk_id", "status", "content_hash", "model_name", "dimension"
        )
    }

    to_embed: list[KnowledgeChunk] = []
    for ch in chunks:
        existing = existing_map.get(ch.id)
        if (
            not force_reindex
            and existing
            and existing["status"] == "ready"
            and existing["content_hash"] == ch.content_hash
            and existing["model_name"] == cfg["model_name"]
            and existing["dimension"] > 0
        ):
            job.skipped_count += 1
        else:
            to_embed.append(ch)

    detected_dim = 0
    try:
        for i in range(0, len(to_embed), max(1, batch_size)):
            batch = to_embed[i : i + batch_size]
            texts = [c.content for c in batch]
            try:
                vectors, model_name, model_ver = generate_embeddings(texts, embed_fn=embed_fn)
                if len(vectors) != len(batch):
                    raise RuntimeError("Embedding count mismatch for batch.")
                saved_recs: list[EmbeddingRecord] = []
                for ch, vec in zip(batch, vectors):
                    dim = len(vec)
                    if dim > 0:
                        detected_dim = dim
                    rec, _ = EmbeddingRecord.objects.update_or_create(
                        chunk=ch,
                        defaults={
                            "model_name": model_name,
                            "model_version": model_ver,
                            "dimension": dim,
                            "vector_json": vec,
                            "content_hash": ch.content_hash,
                            "status": "ready" if dim > 0 else "failed",
                            "error_message": "" if dim > 0 else "Empty embedding vector",
                        },
                    )
                    if dim > 0:
                        job.embedded_count += 1
                        saved_recs.append(rec)
                    else:
                        job.failed_count += 1
                if saved_recs and detected_dim > 0:
                    sync_to_pgvector(saved_recs, detected_dim)
            except Exception as exc:
                for ch in batch:
                    EmbeddingRecord.objects.update_or_create(
                        chunk=ch,
                        defaults={
                            "model_name": cfg["model_name"],
                            "model_version": cfg["model_version"],
                            "dimension": 0,
                            "vector_json": [],
                            "content_hash": ch.content_hash,
                            "status": "failed",
                            "error_message": str(exc)[:1000],
                        },
                    )
                    job.failed_count += 1

        job.dimension = detected_dim
        job.status = "completed" if job.failed_count == 0 or job.embedded_count > 0 else "failed"
        job.finished_at = timezone.now()
        job.save()

        # Rebuild local FAISS index from MySQL so vector search stays synchronized
        if embed_fn is None:
            from .faiss_index import rebuild_faiss_index_from_mysql

            rebuild_faiss_index_from_mysql(model_name=cfg["model_name"])
    except Exception as exc:
        job.status = "failed"
        job.error_message = str(exc)[:1000]
        job.finished_at = timezone.now()
        job.save()

    return job
