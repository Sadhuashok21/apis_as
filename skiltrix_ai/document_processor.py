import html
import os
import re
from pathlib import Path

from bs4 import BeautifulSoup
from django.utils import timezone

from .chunker import chunk_extracted_page
from .extractor import extract_from_html, save_extraction_for_page
from .models import (
    AdminKnowledgeArticle,
    CrawledPage,
    KnowledgeVersionHistory,
    TrainingJob,
    hash_text,
)


def sanitize_html_fragment(raw_html: str) -> str:
    """Strip dangerous tags/attributes from HTML while keeping educational markup and code blocks."""
    soup = BeautifulSoup(raw_html or "", "html.parser")
    for bad in soup(["script", "style", "iframe", "object", "embed", "form"]):
        bad.decompose()
    for tag in soup.find_all(True):
        attrs = dict(tag.attrs)
        for k, v in attrs.items():
            if k.lower().startswith("on"):
                del tag.attrs[k]
            elif k.lower() in ("href", "src") and isinstance(v, str) and v.strip().lower().startswith("javascript:"):
                del tag.attrs[k]
    return str(soup)


def markdown_or_text_to_html(text: str, title: str = "") -> str:
    """Convert Markdown / plain text with fenced code blocks into structured HTML for chunking."""
    lines = (text or "").splitlines()
    out: list[str] = []
    if title:
        out.append(f"<h1>{html.escape(title)}</h1>")

    in_code = False
    code_lang = ""
    code_buf: list[str] = []
    para_buf: list[str] = []

    def flush_para():
        if para_buf:
            joined = " ".join(para_buf).strip()
            if joined:
                out.append(f"<p>{html.escape(joined)}</p>")
            para_buf.clear()

    for line in lines:
        stripped = line.strip()
        if stripped.startswith("```"):
            if not in_code:
                flush_para()
                in_code = True
                code_lang = stripped[3:].strip()
                code_buf.clear()
            else:
                lang_attr = f" class='language-{html.escape(code_lang)}'" if code_lang else ""
                out.append(f"<pre><code{lang_attr}>{html.escape(chr(10).join(code_buf))}</code></pre>")
                in_code = False
                code_lang = ""
                code_buf.clear()
            continue

        if in_code:
            code_buf.append(line)
            continue

        heading_match = re.match(r"^(#{1,6})\s+(.+)$", stripped)
        if heading_match:
            flush_para()
            lvl = len(heading_match.group(1))
            out.append(f"<h{lvl}>{html.escape(heading_match.group(2).strip())}</h{lvl}>")
            continue

        if not stripped:
            flush_para()
        else:
            para_buf.append(stripped)

    if in_code and code_buf:
        out.append(f"<pre><code>{html.escape(chr(10).join(code_buf))}</code></pre>")
    flush_para()
    return "\n".join(out)


def extract_document_content(file_path: str, original_filename: str = "") -> tuple[str, str]:
    """
    Extract (plain_text, structured_html) from PDF, DOCX, TXT, HTML, or Markdown files.
    """
    path = Path(file_path)
    if not path.is_file():
        raise FileNotFoundError(f"Uploaded file not found: {file_path}")

    ext = os.path.splitext(original_filename or path.name)[1].lower()
    if ext == ".pdf":
        from pypdf import PdfReader

        reader = PdfReader(str(path))
        pages_text: list[str] = []
        for idx, page in enumerate(reader.pages, start=1):
            txt = (page.extract_text() or "").strip()
            if txt:
                pages_text.append(f"## Page {idx}\n\n{txt}")
        plain = "\n\n".join(pages_text).strip()
        if not plain:
            raise ValueError("No selectable text could be extracted from this PDF.")
        return plain, markdown_or_text_to_html(plain)

    if ext == ".docx":
        from docx import Document

        doc = Document(str(path))
        parts: list[str] = []
        for para in doc.paragraphs:
            txt = (para.text or "").strip()
            if not txt:
                continue
            style_name = (para.style.name if para.style else "") or ""
            if style_name.startswith("Heading"):
                parts.append(f"## {txt}")
            else:
                parts.append(txt)
        for table in doc.tables:
            for row in table.rows:
                cells = [c.text.strip() for c in row.cells if c.text.strip()]
                if cells:
                    parts.append(" | ".join(cells))
        plain = "\n\n".join(parts).strip()
        if not plain:
            raise ValueError("No text could be extracted from this DOCX document.")
        return plain, markdown_or_text_to_html(plain)

    raw_text = path.read_text(encoding="utf-8", errors="ignore").strip()
    if not raw_text:
        raise ValueError("Uploaded file is empty.")

    if ext in (".html", ".htm"):
        sanitized = sanitize_html_fragment(raw_text)
        soup = BeautifulSoup(sanitized, "html.parser")
        return soup.get_text("\n", strip=True), sanitized

    # .md or .txt
    return raw_text, markdown_or_text_to_html(raw_text)


def ingest_admin_article(article: AdminKnowledgeArticle, user=None) -> TrainingJob:
    """
    Extract, sanitize, chunk, and persist an AdminKnowledgeArticle into MySQL CrawledPage/KnowledgeChunk.
    """
    job = TrainingJob.objects.create(
        job_type="article_ingest",
        status="running",
        target_article=article,
        total_items=1,
        processed_items=0,
        progress_percent=10,
        triggered_by=user if getattr(user, "is_authenticated", False) else None,
        log_summary=f"Starting ingestion for '{article.title}'",
    )
    article.processing_status = "processing"
    article.error_message = ""
    article.save(update_fields=["processing_status", "error_message"])

    try:
        structured_html = ""
        if article.uploaded_file and getattr(article.uploaded_file, "path", None) and os.path.isfile(article.uploaded_file.path):
            plain_text, structured_html = extract_document_content(
                article.uploaded_file.path, article.original_filename
            )
            if not article.content.strip():
                article.content = plain_text
                article.save(update_fields=["content"])
        else:
            raw = (article.content or "").strip()
            if not raw:
                raise ValueError("Article has no text content or uploaded file to train.")
            if "<p>" in raw.lower() or "<h1>" in raw.lower() or "<div>" in raw.lower():
                structured_html = sanitize_html_fragment(raw)
            else:
                structured_html = markdown_or_text_to_html(raw, title=article.title)

        wrapped_html = (
            f"<html><head><title>{html.escape(article.title)}</title>"
            f"<meta name='description' content='{html.escape(article.topic or article.category)}'></head>"
            f"<body><main>{structured_html}</main></body></html>"
        )
        url = f"https://skiltrix.ascentracoresolutions.com/ai-knowledge/articles/{article.article_id}"
        url_h = hash_text(url)
        c_hash = hash_text(wrapped_html)
        now = timezone.now()

        if article.linked_page_id:
            page = article.linked_page
            page.url = url
            page.canonical_url = url
            page.content_hash = c_hash
            page.raw_html = wrapped_html
            page.crawl_status = "crawled"
            page.last_crawled_at = now
            page.is_active = article.is_published
            page.save()
        else:
            page, _ = CrawledPage.objects.update_or_create(
                url_hash=url_h,
                defaults={
                    "url": url,
                    "canonical_url": url,
                    "domain": "skiltrix.ascentracoresolutions.com",
                    "source_type": "cms_page",
                    "http_status": 200,
                    "crawl_status": "crawled",
                    "content_hash": c_hash,
                    "raw_html": wrapped_html,
                    "last_crawled_at": now,
                    "is_active": article.is_published,
                },
            )
            article.linked_page = page
            article.save(update_fields=["linked_page"])

        res = extract_from_html(wrapped_html, source_url=url)
        res.title = article.title
        res.category = article.category or res.category
        extracted = save_extraction_for_page(page, res)
        chunks = chunk_extracted_page(
            page=page,
            extracted=extracted,
            res=res,
            topic=article.topic or article.title,
        )

        # Apply article metadata (language, category, published visibility) onto generated chunks
        if chunks:
            for ch in chunks:
                ch.category = (article.category or ch.category)[:120]
                ch.topic = (article.topic or ch.topic)[:200]
                if article.programming_language:
                    ch.programming_language = article.programming_language[:40]
                ch.is_active = article.is_published
                ch.save(update_fields=["category", "topic", "programming_language", "is_active"])

        article.processing_status = "indexed"
        article.error_message = ""
        article.save(update_fields=["processing_status", "error_message"])

        KnowledgeVersionHistory.objects.create(
            article=article,
            entity_type="article",
            entity_id=article.article_id,
            version=article.version,
            action="trained",
            title_snapshot=article.title[:300],
            audit_note=f"Ingested into {len(chunks)} chunks",
            changed_by=user if getattr(user, "is_authenticated", False) else None,
        )

        job.status = "completed"
        job.processed_items = 1
        job.progress_percent = 100
        job.finished_at = timezone.now()
        job.log_summary = f"Indexed '{article.title}' into {len(chunks)} chunks."
        job.save()
        return job

    except Exception as exc:
        article.processing_status = "failed"
        article.error_message = str(exc)[:2000]
        article.save(update_fields=["processing_status", "error_message"])

        job.status = "failed"
        job.failed_items = 1
        job.progress_percent = 100
        job.error_message = str(exc)[:2000]
        job.finished_at = timezone.now()
        job.log_summary = f"Failed ingesting '{article.title}': {str(exc)[:300]}"
        job.save()
        return job
