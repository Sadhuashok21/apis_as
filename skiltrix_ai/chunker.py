from typing import Optional

from .extractor import ExtractionResult, ExtractedSection
from .models import CrawledPage, ExtractedContent, KnowledgeChunk, hash_text


def _split_prose_with_overlap(text: str, max_chars: int = 1200, overlap_chars: int = 150) -> list[str]:
    clean = (text or "").strip()
    if not clean:
        return []
    if len(clean) <= max_chars:
        return [clean]

    chunks: list[str] = []
    start = 0
    while start < len(clean):
        end = min(len(clean), start + max_chars)
        if end < len(clean):
            # Prefer breaking on sentence or whitespace boundary
            boundary = max(clean.rfind("\n", start, end), clean.rfind(". ", start, end), clean.rfind(" ", start, end))
            if boundary > start + max_chars // 2:
                end = boundary + 1
        piece = clean[start:end].strip()
        if piece:
            chunks.append(piece)
        if end >= len(clean):
            break
        start = max(end - overlap_chars, start + 1)
    return chunks


def chunk_extracted_page(
    page: CrawledPage,
    extracted: ExtractedContent,
    res: ExtractionResult,
    max_chars: int = 1200,
    overlap_chars: int = 150,
    topic: str = "",
) -> list[KnowledgeChunk]:
    """
    Convert ExtractedResult sections into KnowledgeChunk records with full metadata.
    Removes obsolete chunks for the page so incremental re-indexing stays clean.
    """
    KnowledgeChunk.objects.filter(page=page).delete()

    page_title = (res.title or extracted.title or page.url)[:300]
    source_url = (page.canonical_url or page.url)[:700]
    category = (res.category or extracted.category or "")[:120]

    # Group consecutive prose sections under the same heading before splitting
    grouped: list[ExtractedSection] = []
    for sec in res.sections:
        if (
            sec.content_type == "prose"
            and grouped
            and grouped[-1].content_type == "prose"
            and grouped[-1].heading == sec.heading
            and len(grouped[-1].text) + len(sec.text) + 2 <= max_chars
        ):
            grouped[-1].text = f"{grouped[-1].text}\n\n{sec.text}"
        else:
            grouped.append(
                ExtractedSection(
                    heading=sec.heading,
                    content_type=sec.content_type,
                    text=sec.text,
                    programming_language=sec.programming_language,
                    explanation=sec.explanation,
                )
            )

    created_chunks: list[KnowledgeChunk] = []
    idx = 0

    for sec in grouped:
        heading = (sec.heading or page_title)[:300]
        sec_topic = (topic or heading or category)[:200]

        if sec.content_type == "code":
            lang = sec.programming_language or "text"
            explanation_prefix = f"{sec.explanation.strip()}\n\n" if sec.explanation.strip() else ""
            chunk_text = f"{explanation_prefix}```{lang}\n{sec.text}\n```"
            c_hash = hash_text(chunk_text)
            created_chunks.append(
                KnowledgeChunk.objects.create(
                    page=page,
                    extracted_content=extracted,
                    page_title=page_title,
                    source_url=source_url,
                    category=category,
                    topic=sec_topic,
                    heading=heading,
                    chunk_index=idx,
                    content_type="code",
                    programming_language=lang[:40],
                    content=chunk_text,
                    token_estimate=max(1, len(chunk_text) // 4),
                    content_hash=c_hash,
                )
            )
            idx += 1
            continue

        if sec.content_type in ("faq", "table"):
            parts = _split_prose_with_overlap(sec.text, max_chars=max_chars, overlap_chars=overlap_chars)
            for part in parts:
                c_hash = hash_text(part)
                created_chunks.append(
                    KnowledgeChunk.objects.create(
                        page=page,
                        extracted_content=extracted,
                        page_title=page_title,
                        source_url=source_url,
                        category=category,
                        topic=sec_topic,
                        heading=heading,
                        chunk_index=idx,
                        content_type=sec.content_type,
                        programming_language="",
                        content=part,
                        token_estimate=max(1, len(part) // 4),
                        content_hash=c_hash,
                    )
                )
                idx += 1
            continue

        # Prose
        parts = _split_prose_with_overlap(sec.text, max_chars=max_chars, overlap_chars=overlap_chars)
        for part in parts:
            full_text = f"{heading}\n\n{part}" if heading and not part.startswith(heading) else part
            c_hash = hash_text(full_text)
            created_chunks.append(
                KnowledgeChunk.objects.create(
                    page=page,
                    extracted_content=extracted,
                    page_title=page_title,
                    source_url=source_url,
                    category=category,
                    topic=sec_topic,
                    heading=heading,
                    chunk_index=idx,
                    content_type="prose",
                    programming_language="",
                    content=full_text,
                    token_estimate=max(1, len(full_text) // 4),
                    content_hash=c_hash,
                )
            )
            idx += 1

    return created_chunks
