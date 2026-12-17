import hashlib
import logging
import math
import re
import time
from collections import Counter
from dataclasses import dataclass
from typing import Callable, Optional
from django.core.cache import cache
from django.db.models import Q

from .embeddings import cosine_similarity, generate_embeddings
from .faiss_index import search_faiss
from .models import EmbeddingRecord, FAQKnowledge, KnowledgeChunk, VerifiedQA

logger = logging.getLogger("skiltrix_ai.retrieval")

STOP_WORDS = {
    "a", "about", "an", "and", "are", "as", "at", "base", "be", "best", "between",
    "by", "can", "code", "could", "detail", "details", "different", "do", "does",
    "example", "examples", "exist", "explain", "find", "first", "for", "from",
    "give", "good", "handling", "help", "how", "i", "in", "is", "it", "its",
    "know", "knowledge", "learn", "list", "make", "me", "mean", "means", "more",
    "need", "not", "of", "on", "or", "please", "program", "show", "skiltrix",
    "some", "something", "step", "steps", "tell", "that", "the", "this", "to",
    "type", "types", "use", "used", "using", "want", "way", "what", "when",
    "where", "which", "who", "why", "with", "work", "working", "works", "would",
    "you", "your",
}

_SYNONYM_MAP: dict[str, tuple[str, ...]] = {
    "exception": ("try", "except", "catch", "throw", "error"),
    "exceptions": ("exception", "try", "except", "catch"),
    "array": ("arrays", "list"),
    "arrays": ("array", "list"),
    "inheritance": ("extends", "subclass", "super", "inherit"),
    "loop": ("loops", "for", "while", "iteration"),
    "loops": ("loop", "for", "while"),
    "function": ("functions", "def", "method"),
    "functions": ("function", "def", "method"),
    "method": ("methods", "function"),
    "methods": ("method", "function"),
    "android": ("studio", "activity", "xml"),
}

INJECTION_PATTERNS = (
    r"ignore\s+(all\s+)?(previous|prior|above)\s+instructions",
    r"system\s+prompt",
    r"you\s+are\s+now\s+",
    r"disregard\s+strict\s+knowledge\s+rules",
)

_TOKEN_RE = re.compile(r"[a-z0-9_+#]+")


def sanitize_crawled_text(text: str) -> str:
    """Treat crawled HTML text strictly as untrusted data, neutralizing prompt-injection phrases."""
    cleaned = text or ""
    for pat in INJECTION_PATTERNS:
        cleaned = re.sub(pat, "[redacted-instruction]", cleaned, flags=re.IGNORECASE)
    return cleaned


def _tokenize_text(text: str) -> list[str]:
    return _TOKEN_RE.findall((text or "").lower())


def tokenize_query(query: str) -> list[str]:
    clean = re.sub(r"^\[Page context:[^\]]*\]\s*", "", (query or "").strip(), flags=re.IGNORECASE)
    tokens = _tokenize_text(clean)
    meaningful = [
        t for t in tokens
        if t not in STOP_WORDS and len(t) > 1 and not (t.isdigit() and len(t) <= 2)
    ]
    # Deduplicate while preserving order
    seen: set[str] = set()
    ordered: list[str] = []
    for tok in meaningful:
        if tok not in seen:
            seen.add(tok)
            ordered.append(tok)
    return ordered


def _expand_query_tokens(tokens: list[str]) -> list[str]:
    expanded = list(tokens)
    seen = set(tokens)
    for tok in tokens:
        for syn in _SYNONYM_MAP.get(tok, ()):
            if syn not in seen:
                seen.add(syn)
                expanded.append(syn)
    return expanded


def _is_valid_source_url(url: str) -> bool:
    u = (url or "").strip().lower()
    return u.startswith("http://") or u.startswith("https://") or u.startswith("/")


@dataclass
class RetrievedChunk:
    chunk: KnowledgeChunk
    semantic_score: float
    keyword_score: float
    hybrid_score: float
    sanitized_content: str
    is_verified_qa: bool = False
    verified_qa_id: str = ""


def lexical_score(query_tokens: list[str], chunk: KnowledgeChunk, phrase: str = "") -> float:
    """
    Whole-word lexical + field-weighted score (0..1).
    Prevents false substring matches such as 'hi' matching 'phishing'.
    """
    if not query_tokens:
        return 0.0

    title_tokens = Counter(_tokenize_text(chunk.page_title or ""))
    heading_tokens = Counter(_tokenize_text(chunk.heading or ""))
    topic_tokens = Counter(_tokenize_text(chunk.topic or ""))
    lang_tokens = Counter(_tokenize_text(chunk.programming_language or ""))
    content_tokens = Counter(_tokenize_text(chunk.content or ""))

    matched_tokens = 0
    weighted_sum = 0.0
    for tok in query_tokens:
        in_title = tok in title_tokens or (len(tok) >= 5 and any(k.startswith(tok) for k in title_tokens))
        in_heading = tok in heading_tokens or (len(tok) >= 5 and any(k.startswith(tok) for k in heading_tokens))
        in_topic = tok in topic_tokens or (len(tok) >= 5 and any(k.startswith(tok) for k in topic_tokens))
        in_lang = tok in lang_tokens
        in_content = tok in content_tokens or (len(tok) >= 5 and any(k.startswith(tok) for k in content_tokens))

        if in_title or in_heading or in_topic or in_lang or in_content:
            matched_tokens += 1

        if in_title:
            weighted_sum += 1.8
        elif in_heading:
            weighted_sum += 1.5
        elif in_topic or in_lang:
            weighted_sum += 1.3
        elif in_content:
            tf = min(3, content_tokens[tok])
            weighted_sum += 0.85 + 0.15 * (tf - 1)

    coverage = matched_tokens / len(query_tokens)
    if matched_tokens == 0:
        return 0.0

    base_score = weighted_sum / max(1.0, len(query_tokens) * 1.35)

    # Exact multi-word phrase boost
    phrase_bonus = 0.0
    if phrase and len(query_tokens) >= 2:
        p = phrase.lower()
        if p in (chunk.page_title or "").lower() or p in (chunk.heading or "").lower():
            phrase_bonus = 0.25
        elif p in (chunk.content or "").lower():
            phrase_bonus = 0.15

    # Prefer introductory/overview chunks when scores are otherwise tied
    intro_bonus = 0.05 if getattr(chunk, "chunk_index", 99) == 0 else 0.0

    return min(1.0, (base_score * (0.55 + 0.45 * coverage)) + phrase_bonus + intro_bonus)


def _bm25_scores(query_tokens: list[str], chunks: list[KnowledgeChunk]) -> dict[int, float]:
    """Compute normalized BM25 scores across candidate chunks using whole-word tokens."""
    if not query_tokens or not chunks:
        return {}

    n_docs = len(chunks)
    doc_counters: dict[int, Counter] = {}
    doc_lens: dict[int, int] = {}
    df: Counter = Counter()

    for ch in chunks:
        combined = (
            f"{ch.page_title or ''} {ch.page_title or ''} "
            f"{ch.heading or ''} {ch.topic or ''} "
            f"{ch.programming_language or ''} {ch.content or ''}"
        )
        toks = _tokenize_text(combined)
        cnt = Counter(toks)
        doc_counters[ch.id] = cnt
        doc_lens[ch.id] = max(1, len(toks))
        for qt in set(query_tokens):
            if cnt.get(qt, 0) > 0:
                df[qt] += 1

    avgdl = sum(doc_lens.values()) / max(1, n_docs)
    k1 = 1.5
    b = 0.75

    raw_scores: dict[int, float] = {}
    max_raw = 0.0
    for ch in chunks:
        cnt = doc_counters[ch.id]
        dl = doc_lens[ch.id]
        score = 0.0
        for qt in query_tokens:
            tf = cnt.get(qt, 0)
            if tf <= 0:
                continue
            idf = math.log(1.0 + (n_docs - df[qt] + 0.5) / (df[qt] + 0.5))
            denom = tf + k1 * (1.0 - b + b * (dl / max(1.0, avgdl)))
            score += idf * ((tf * (k1 + 1.0)) / max(1e-6, denom))
        raw_scores[ch.id] = score
        if score > max_raw:
            max_raw = score

    if max_raw <= 0.0:
        return {ch.id: 0.0 for ch in chunks}
    return {cid: val / max_raw for cid, val in raw_scores.items()}


RETRIEVAL_CONFIGS = {
    "definition": {
        "top_k": 3,
        "min_score": 0.34,
        "per_page_limit": 2,
        "prefer_types": {"prose"},
        "boost_headings": ("what is", "introduction", "overview", "definition"),
        "penalize_headings": ("step ", "install", "uninstall", "system requirements"),
        "penalize_titles": ("how to build", "chatbot", "login", "signup"),
    },
    "tutorial": {
        "top_k": 5,
        "min_score": 0.28,
        "per_page_limit": 5,
        "prefer_types": {"prose", "code", "code_example"},
        "boost_headings": ("step ", "install", "installation", "setup", "create", "first", "getting started"),
        "penalize_headings": (),
        "penalize_titles": (),
    },
    "faq": {
        "top_k": 4,
        "min_score": 0.30,
        "per_page_limit": 2,
        "prefer_types": {"faq", "prose"},
        "boost_headings": ("faq", "frequently asked"),
        "penalize_titles": (),
    },
    "code_example": {
        "top_k": 5,
        "min_score": 0.28,
        "per_page_limit": 3,
        "prefer_types": {"code", "code_example", "prose"},
        "boost_headings": ("example", "syntax", "program", "code"),
        "penalize_titles": (),
    },
    "compiler_doc": {
        "top_k": 4,
        "min_score": 0.30,
        "per_page_limit": 2,
        "prefer_types": {"prose", "code"},
        "boost_headings": ("compiler", "error", "debug"),
        "penalize_titles": (),
    },
    "programming_concept": {
        "top_k": 5,
        "min_score": 0.30,
        "per_page_limit": 2,
        "prefer_types": {"prose", "code", "code_example"},
        "boost_headings": ("overview", "syntax", "example"),
        "penalize_titles": (),
    },
}


def retrieve_verified_qa_matches(
    clean_query: str,
    query_tokens: list[str],
    category: str = "",
    programming_language: str = "",
    query_vec: Optional[list[float]] = None,
    embed_fn: Optional[Callable[[list[str]], list[list[float]]]] = None,
) -> list[RetrievedChunk]:
    """
    Search VerifiedQA (admin-taught Q&As with alternative questions & keywords) and active FAQKnowledge.
    Verified admin answers receive a priority ranking boost.
    """
    qs = VerifiedQA.objects.select_related("linked_article", "linked_article__linked_page").filter(
        is_verified=True, is_published=True
    )
    if category:
        qs = qs.filter(category__iexact=category.strip())
    if programming_language:
        qs = qs.filter(programming_language__iexact=programming_language.strip())

    qas = list(qs[:300])
    if not qas:
        return []

    q_lower = clean_query.lower().strip()
    q_tok_set = set(query_tokens)
    qa_texts: list[str] = []
    for qa in qas:
        alts = " ".join(qa.alternative_questions or [])
        kws = " ".join(qa.keywords or [])
        qa_texts.append(f"{qa.question} {alts} {kws} {qa.topic}")

    qa_vecs: list[list[float]] = []
    if query_vec:
        try:
            qa_vecs, _, _ = generate_embeddings(qa_texts, embed_fn=embed_fn)
        except Exception:
            qa_vecs = []

    matches: list[RetrievedChunk] = []
    for idx, qa in enumerate(qas):
        all_questions = [qa.question] + list(qa.alternative_questions or [])
        exact_hit = any(q_lower == aq.strip().lower() for aq in all_questions if aq)
        phrase_hit = any(q_lower in aq.strip().lower() or aq.strip().lower() in q_lower for aq in all_questions if len(aq.strip()) >= 5)

        doc_tokens = set(_tokenize_text(qa_texts[idx]))
        overlap = len(q_tok_set & doc_tokens) / max(1, len(q_tok_set)) if q_tok_set else 0.0
        sem = max(0.0, cosine_similarity(query_vec, qa_vecs[idx])) if (query_vec and idx < len(qa_vecs)) else 0.0

        score = max(0.55 * sem + 0.45 * overlap, 0.95 if exact_hit else (0.78 if phrase_hit else 0.0))
        if overlap >= 0.5 or exact_hit or phrase_hit or sem >= 0.45:
            score = min(1.0, score + 0.18)  # Verified admin priority boost
        if score < 0.42:
            continue

        src_url = (
            f"https://skiltrix.ascentracoresolutions.com/ai-knowledge/articles/{qa.linked_article.article_id}"
            if qa.linked_article_id
            else f"/ai-knowledge/qa/{qa.qa_id}"
        )
        synthetic_chunk = KnowledgeChunk(
            id=0,
            chunk_id=f"vqa_{qa.qa_id}",
            page_id=qa.linked_article.linked_page_id if (qa.linked_article_id and qa.linked_article.linked_page_id) else 0,
            page_title=qa.question[:300],
            source_url=src_url,
            category=qa.category or "Verified Q&A",
            topic=qa.topic or qa.category or "Verified Q&A",
            heading=qa.question[:300],
            chunk_index=0,
            content_type="faq",
            programming_language=qa.programming_language or "",
            content=f"**{qa.question}**\n\n{qa.answer}",
            content_hash=qa.qa_id,
        )
        matches.append(
            RetrievedChunk(
                chunk=synthetic_chunk,
                semantic_score=round(sem, 4),
                keyword_score=round(overlap, 4),
                hybrid_score=round(score, 4),
                sanitized_content=sanitize_crawled_text(synthetic_chunk.content),
                is_verified_qa=True,
                verified_qa_id=qa.qa_id,
            )
        )

    matches.sort(key=lambda m: m.hybrid_score, reverse=True)
    return matches[:3]


def retrieve_knowledge(
    query: str,
    top_k: int = 5,
    category: str = "",
    programming_language: str = "",
    content_type: str = "",
    min_score: float = 0.30,
    retrieval_mode: str = "programming_concept",
    embed_fn: Optional[Callable[[list[str]], list[list[float]]]] = None,
) -> list[RetrievedChunk]:
    """
    Hybrid BM25 + lexical + semantic retrieval over SkilTrix KnowledgeChunk records.
    - Enforces whole-word token matching and multi-term coverage
    - Applies configurable similarity threshold (min_score)
    - Validates source URLs and deduplicates by content_hash
    - Caches deterministic queries for performance
    """
    t0 = time.monotonic()
    clean_query = (query or "").strip()
    if not clean_query:
        return []

    query_tokens = tokenize_query(clean_query)
    if not query_tokens:
        return []

    cfg = RETRIEVAL_CONFIGS.get(retrieval_mode, RETRIEVAL_CONFIGS["programming_concept"])
    eff_top_k = min(top_k, cfg["top_k"]) if top_k else cfg["top_k"]
    eff_min_score = max(min_score, cfg["min_score"]) if min_score else cfg["min_score"]
    per_page_limit = cfg["per_page_limit"]

    cache_key = ""
    if embed_fn is None:
        raw_key = f"skai_ret:{clean_query.lower()}|{eff_top_k}|{category}|{programming_language}|{content_type}|{eff_min_score}|{retrieval_mode}"
        cache_key = "skai_ret_" + hashlib.sha256(raw_key.encode("utf-8")).hexdigest()[:32]
        cached = cache.get(cache_key)
        if cached is not None:
            logger.info("Retrieval cache hit query=%r results=%d", clean_query[:80], len(cached))
            return cached

    expanded_tokens = _expand_query_tokens(query_tokens)

    # Attempt semantic vector query first so FAISS can retrieve across the full corpus
    query_vec: list[float] = []
    try:
        vecs, _, _ = generate_embeddings([clean_query], embed_fn=embed_fn)
        if vecs:
            query_vec = vecs[0]
    except Exception:
        query_vec = []

    verified_matches = retrieve_verified_qa_matches(
        clean_query=clean_query,
        query_tokens=query_tokens,
        category=category,
        programming_language=programming_language,
        query_vec=query_vec,
        embed_fn=embed_fn,
    )

    qs = KnowledgeChunk.objects.select_related("page").filter(is_active=True, page__is_active=True)
    if category:
        qs = qs.filter(category__iexact=category.strip())
    if programming_language:
        qs = qs.filter(programming_language__iexact=programming_language.strip())
    if content_type:
        qs = qs.filter(content_type=content_type.strip())

    # 1) FAISS semantic top-K across all indexed chunks
    faiss_scores: dict[int, float] = {}
    if query_vec and embed_fn is None:
        for cid, fscore in search_faiss(query_vec, top_k=60):
            faiss_scores[cid] = max(0.0, fscore)

    # 2) DB lexical candidate pool using primary + expanded tokens
    q_filter = Q()
    for tok in expanded_tokens[:10]:
        q_filter |= (
            Q(page_title__icontains=tok)
            | Q(heading__icontains=tok)
            | Q(topic__icontains=tok)
            | Q(programming_language__icontains=tok)
            | Q(content__icontains=tok)
        )
    db_candidates = list(qs.filter(q_filter)[:800])
    cand_map: dict[int, KnowledgeChunk] = {c.id: c for c in db_candidates}

    missing_faiss_ids = [cid for cid in faiss_scores if cid not in cand_map]
    if missing_faiss_ids:
        for ch in qs.filter(id__in=missing_faiss_ids):
            cand_map[ch.id] = ch

    candidates = [
        ch for ch in cand_map.values()
        if _is_valid_source_url(ch.source_url) and len((ch.content or "").strip()) >= 25
    ]
    if not candidates:
        if verified_matches:
            return verified_matches[:eff_top_k]
        logger.info("Retrieval query=%r candidates=0 latency_ms=%d", clean_query[:80], int((time.monotonic() - t0) * 1000))
        return []

    bm25_map = _bm25_scores(query_tokens, candidates)
    phrase = " ".join(query_tokens)

    # Fallback: load MySQL EmbeddingRecord vectors only for candidates not scored by FAISS
    ready_embeddings: dict[int, list[float]] = {}
    need_db_vecs = [c.id for c in candidates if c.id not in faiss_scores]
    if query_vec and need_db_vecs:
        ready_embeddings = {
            rec.chunk_id: rec.vector_json
            for rec in EmbeddingRecord.objects.filter(chunk_id__in=need_db_vecs, status="ready")
            if rec.vector_json
        }

    scored: list[tuple[float, RetrievedChunk]] = []
    for ch in candidates:
        lex = lexical_score(query_tokens, ch, phrase=phrase)
        bm25 = bm25_map.get(ch.id, 0.0)
        kw = 0.60 * lex + 0.40 * bm25

        if ch.id in faiss_scores:
            sem = faiss_scores[ch.id]
        elif query_vec and ch.id in ready_embeddings:
            sem = max(0.0, cosine_similarity(query_vec, ready_embeddings[ch.id]))
        else:
            sem = 0.0

        # Skip only when BOTH lexical/BM25 AND semantic similarity are weak
        if lex <= 0.0 and bm25 < 0.25 and sem < 0.42:
            continue

        if sem > 0.0:
            hybrid = 0.55 * sem + 0.45 * kw
        else:
            hybrid = kw

        # Apply retrieval-mode adjustments (definition vs tutorial vs code_example)
        title_l = (ch.page_title or "").lower()
        heading_l = (ch.heading or "").lower()
        if ch.content_type in cfg["prefer_types"]:
            hybrid += 0.04
        if any(b in heading_l for b in cfg["boost_headings"]):
            hybrid += 0.16
        if retrieval_mode == "definition" and getattr(ch, "chunk_index", 99) <= 1:
            hybrid += 0.10
        # Boost when the page title itself directly matches the non-action subject tokens (e.g. 'Android Studio')
        subject_tokens = [t for t in query_tokens if t not in {"install", "create", "build", "setup", "project", "use", "using"}]
        if subject_tokens and all(st in title_l for st in subject_tokens):
            hybrid += 0.22
        if any(ph in heading_l for ph in cfg.get("penalize_headings", ())):
            hybrid -= 0.40
        if any(p in title_l for p in cfg["penalize_titles"]):
            hybrid -= 0.35

        if hybrid >= eff_min_score:
            scored.append((
                hybrid,
                RetrievedChunk(
                    chunk=ch,
                    semantic_score=round(sem, 4),
                    keyword_score=round(kw, 4),
                    hybrid_score=round(min(1.0, max(0.0, hybrid)), 4),
                    sanitized_content=sanitize_crawled_text(ch.content),
                ),
            ))

    scored.sort(key=lambda pair: (pair[0], pair[1].keyword_score), reverse=True)
    ranked_items = verified_matches + [pair[1] for pair in scored]

    if not ranked_items:
        logger.info(
            "Retrieval query=%r candidates=%d passed_threshold=0 latency_ms=%d",
            clean_query[:80], len(candidates), int((time.monotonic() - t0) * 1000),
        )
        return []

    # Topic coherence gate: do not mix weak unrelated sections with a strong top hit
    top_score = ranked_items[0].hybrid_score
    top_page_id = ranked_items[0].chunk.page_id
    coherence_floor = max(eff_min_score, top_score * 0.55)

    results: list[RetrievedChunk] = []
    seen_hashes: set[str] = set()
    seen_snippets: set[str] = set()
    per_page_counts: dict[int, int] = {}
    for item in ranked_items:
        if not item.is_verified_qa and item.hybrid_score < coherence_floor:
            continue
        if (
            not ranked_items[0].is_verified_qa
            and retrieval_mode in ("definition", "tutorial")
            and top_score >= 0.70
            and item.chunk.page_id != top_page_id
        ):
            continue
        h = item.chunk.content_hash
        if h and h in seen_hashes:
            continue
        norm_snip = re.sub(r"\s+", " ", item.sanitized_content[:180].lower()).strip()
        if norm_snip in seen_snippets:
            continue
        p_id = item.chunk.page_id
        if per_page_counts.get(p_id, 0) >= per_page_limit:
            continue
        if h:
            seen_hashes.add(h)
        seen_snippets.add(norm_snip)
        per_page_counts[p_id] = per_page_counts.get(p_id, 0) + 1
        results.append(item)
        if len(results) >= eff_top_k:
            break

    logger.info(
        "Retrieval query=%r candidates=%d returned=%d top_score=%.4f latency_ms=%d",
        clean_query[:80], len(candidates), len(results),
        results[0].hybrid_score if results else 0.0,
        int((time.monotonic() - t0) * 1000),
    )

    if cache_key and embed_fn is None:
        cache.set(cache_key, results, timeout=120)

    return results
