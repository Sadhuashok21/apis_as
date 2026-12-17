import json
import re
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlparse

from bs4 import BeautifulSoup, Tag

from .models import CodeExample, CrawledPage, ExtractedContent, FAQKnowledge, hash_text


IRRELEVANT_TAGS = ("script", "style", "noscript", "iframe", "svg", "nav", "footer", "aside", "form")
IRRELEVANT_CLASS_KEYWORDS = (
    "navbar", "nav-menu", "footer", "sidebar", "cookie", "banner",
    "advertisement", "ad-slot", "adsense", "tracking", "social-share", "breadcrumb-ad",
)

LANG_ALIASES = {
    "py": "python",
    "python3": "python",
    "js": "javascript",
    "ts": "typescript",
    "c++": "cpp",
    "cxx": "cpp",
    "c#": "csharp",
    "cs": "csharp",
    "sh": "bash",
    "shell": "bash",
}


def detect_programming_language(tag: Tag, code_text: str = "") -> str:
    classes = " ".join(tag.get("class", []) if isinstance(tag.get("class"), list) else [str(tag.get("class", ""))])
    for attr_val in (classes, str(tag.get("data-language", "")), str(tag.get("lang", ""))):
        m = re.search(r"(?:language-|lang-|brush:\s*)([a-zA-Z0-9_+#-]+)", attr_val, re.IGNORECASE)
        if m:
            raw = m.group(1).lower()
            return LANG_ALIASES.get(raw, raw)

    sample = (code_text or "")[:400]
    if "public class " in sample or "System.out.println" in sample:
        return "java"
    if "#include <iostream>" in sample or "std::cout" in sample:
        return "cpp"
    if "#include <stdio.h>" in sample or "printf(" in sample:
        return "c"
    if "def " in sample or ("import " in sample and ":" in sample):
        return "python"
    if "SELECT " in sample.upper() and "FROM " in sample.upper():
        return "sql"
    if "console.log(" in sample or "function " in sample:
        return "javascript"
    return ""


@dataclass
class ExtractedSection:
    heading: str
    content_type: str  # "prose" | "code" | "table" | "faq"
    text: str
    programming_language: str = ""
    explanation: str = ""


@dataclass
class ExtractionResult:
    title: str = ""
    meta_description: str = ""
    canonical_url: str = ""
    category: str = ""
    breadcrumbs: list[str] = field(default_factory=list)
    headings: list[dict[str, str]] = field(default_factory=list)
    sections: list[ExtractedSection] = field(default_factory=list)
    tables: list[list[list[str]]] = field(default_factory=list)
    faqs: list[dict[str, str]] = field(default_factory=list)
    code_examples: list[dict[str, str]] = field(default_factory=list)
    image_alts: list[str] = field(default_factory=list)
    main_text: str = ""


def _is_irrelevant(el: Tag) -> bool:
    if not isinstance(el, Tag) or getattr(el, "attrs", None) is None:
        return False
    if el.name in IRRELEVANT_TAGS:
        return True
    cls = " ".join(el.get("class", []) if isinstance(el.get("class"), list) else [str(el.get("class", ""))]).lower()
    el_id = str(el.get("id", "")).lower()
    combined = f"{cls} {el_id}"
    return any(kw in combined for kw in IRRELEVANT_CLASS_KEYWORDS)


def extract_from_html(html: str, source_url: str = "") -> ExtractionResult:
    soup = BeautifulSoup(html or "", "lxml")
    res = ExtractionResult()

    # Title & meta
    if soup.title and soup.title.string:
        res.title = soup.title.string.strip()
    meta_desc = soup.find("meta", attrs={"name": re.compile(r"^description$", re.I)})
    if meta_desc and meta_desc.get("content"):
        res.meta_description = str(meta_desc["content"]).strip()

    canonical = soup.find("link", rel="canonical")
    res.canonical_url = str(canonical["href"]).strip() if canonical and canonical.get("href") else source_url

    # JSON-LD FAQPage extraction before stripping scripts
    for script_tag in soup.find_all("script", attrs={"type": "application/ld+json"}):
        try:
            payload = json.loads(script_tag.string or "{}")
            items = payload if isinstance(payload, list) else [payload]
            for obj in items:
                if isinstance(obj, dict) and obj.get("@type") == "FAQPage":
                    for entity in obj.get("mainEntity", []):
                        q = str(entity.get("name", "")).strip()
                        ans_obj = entity.get("acceptedAnswer") or {}
                        a = str(ans_obj.get("text", "")).strip()
                        if q and a:
                            res.faqs.append({"question": q, "answer": a})
        except Exception:
            continue

    # Breadcrumbs
    for bc in soup.select("[aria-label*='breadcrumb' i] a, .breadcrumb a, .breadcrumbs a"):
        txt = bc.get_text(" ", strip=True)
        if txt:
            res.breadcrumbs.append(txt)

    # Category inference from URL or breadcrumbs
    if res.breadcrumbs and len(res.breadcrumbs) > 1:
        res.category = res.breadcrumbs[1]
    elif source_url:
        parts = [p for p in urlparse(source_url).path.split("/") if p]
        if parts:
            res.category = parts[1] if len(parts) > 1 and parts[0] in ("courses", "tutorials") else parts[0]

    # Strip irrelevant DOM elements
    for tag in list(soup.find_all(True)):
        if _is_irrelevant(tag):
            tag.decompose()

    root = soup.find("main") or soup.find("article") or soup.body or soup

    # Image alts
    for img in root.find_all("img"):
        alt = str(img.get("alt", "")).strip()
        if alt:
            res.image_alts.append(alt)

    current_heading = res.title or "Overview"
    last_prose_buffer = ""

    for el in root.find_all(["h1", "h2", "h3", "h4", "h5", "h6", "p", "ul", "ol", "pre", "table", "dl"]):
        # Skip nested elements already handled by parent pre/table/dl/ul/ol
        if el.find_parent(["pre", "table", "dl"]):
            continue
        if el.name in ("p",) and el.find_parent(["ul", "ol"]):
            continue

        if el.name in ("h1", "h2", "h3", "h4", "h5", "h6"):
            heading_text = el.get_text(" ", strip=True)
            if heading_text:
                current_heading = heading_text
                res.headings.append({"level": el.name, "text": heading_text})
                if el.name == "h1" and not res.title:
                    res.title = heading_text
            continue

        if el.name == "pre":
            code_tag = el.find("code") or el
            raw_code = code_tag.get_text("\n", strip=False).strip("\n\r")
            if raw_code:
                lang = detect_programming_language(code_tag, raw_code) or detect_programming_language(el, raw_code)
                res.code_examples.append({
                    "title": current_heading,
                    "programming_language": lang or "text",
                    "code": raw_code,
                    "explanation": last_prose_buffer[-400:],
                })
                res.sections.append(ExtractedSection(
                    heading=current_heading,
                    content_type="code",
                    text=raw_code,
                    programming_language=lang or "text",
                    explanation=last_prose_buffer[-300:],
                ))
            continue

        if el.name == "table":
            rows: list[list[str]] = []
            for tr in el.find_all("tr"):
                cells = [c.get_text(" ", strip=True) for c in tr.find_all(["th", "td"])]
                if any(cells):
                    rows.append(cells)
            if rows:
                res.tables.append(rows)
                table_md = "\n".join(" | ".join(r) for r in rows)
                res.sections.append(ExtractedSection(
                    heading=current_heading,
                    content_type="table",
                    text=table_md,
                ))
            continue

        if el.name == "dl":
            dts = el.find_all("dt")
            dds = el.find_all("dd")
            for dt, dd in zip(dts, dds):
                q = dt.get_text(" ", strip=True)
                a = dd.get_text(" ", strip=True)
                if q and a:
                    res.faqs.append({"question": q, "answer": a})
                    res.sections.append(ExtractedSection(
                        heading=current_heading,
                        content_type="faq",
                        text=f"Q: {q}\nA: {a}",
                    ))
            continue

        if el.name in ("ul", "ol"):
            items = [li.get_text(" ", strip=True) for li in el.find_all("li", recursive=False)]
            items = [it for it in items if it]
            if items:
                prefix = lambda idx: f"{idx + 1}." if el.name == "ol" else "-"
                list_text = "\n".join(f"{prefix(i)} {it}" for i, it in enumerate(items))
                last_prose_buffer = list_text
                res.sections.append(ExtractedSection(
                    heading=current_heading,
                    content_type="prose",
                    text=list_text,
                ))
            continue

        # Paragraph (preserve inline code markers cleanly)
        text = el.get_text(" ", strip=True)
        if text:
            last_prose_buffer = text
            res.sections.append(ExtractedSection(
                heading=current_heading,
                content_type="prose",
                text=text,
            ))

    # Add JSON-LD FAQs as sections if not already duplicated
    existing_faq_q = {s.text.splitlines()[0].replace("Q: ", "").strip() for s in res.sections if s.content_type == "faq"}
    for faq in res.faqs:
        if faq["question"] not in existing_faq_q:
            res.sections.append(ExtractedSection(
                heading="FAQ",
                content_type="faq",
                text=f"Q: {faq['question']}\nA: {faq['answer']}",
            ))

    res.main_text = "\n\n".join(s.text for s in res.sections if s.text)
    return res


def save_extraction_for_page(page: CrawledPage, res: ExtractionResult) -> ExtractedContent:
    """Persist ExtractedContent, FAQKnowledge, and CodeExample records for a CrawledPage."""
    word_count = len(res.main_text.split())
    extracted_hash = hash_text(res.main_text)

    extracted, _ = ExtractedContent.objects.update_or_create(
        page=page,
        defaults={
            "title": (res.title or page.url)[:300],
            "meta_description": res.meta_description,
            "category": res.category[:120],
            "breadcrumbs": res.breadcrumbs,
            "headings": res.headings,
            "main_text": res.main_text,
            "tables_json": res.tables,
            "image_alts": res.image_alts,
            "word_count": word_count,
            "content_hash": extracted_hash,
        },
    )

    # Refresh FAQs for this page
    FAQKnowledge.objects.filter(page=page).delete()
    for faq in res.faqs:
        FAQKnowledge.objects.create(
            page=page,
            question=faq["question"],
            answer=faq["answer"],
            category=res.category[:120],
            source_url=page.canonical_url or page.url,
            content_hash=hash_text(f"{faq['question']}::{faq['answer']}"),
        )

    # Refresh CodeExamples for this page
    CodeExample.objects.filter(page=page).delete()
    for ex in res.code_examples:
        CodeExample.objects.create(
            page=page,
            title=ex["title"][:255],
            programming_language=ex["programming_language"][:40],
            code=ex["code"],
            explanation=ex.get("explanation", ""),
            source_url=page.canonical_url or page.url,
            content_hash=hash_text(ex["code"]),
        )

    return extracted
