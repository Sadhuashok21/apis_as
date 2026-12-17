from pathlib import Path
from django.conf import settings
from django.utils import timezone

from .chunker import chunk_extracted_page
from .extractor import extract_from_html, save_extraction_for_page
from .models import CrawledPage, hash_text


def process_crawled_page(page: CrawledPage, max_chars: int = 1200, overlap_chars: int = 150, topic: str = "") -> int:
    """Extract and chunk a single CrawledPage. Returns number of chunks created."""
    if not page.raw_html or not page.is_active:
        return 0
    res = extract_from_html(page.raw_html, source_url=page.canonical_url or page.url)
    extracted = save_extraction_for_page(page, res)
    chunks = chunk_extracted_page(
        page=page,
        extracted=extracted,
        res=res,
        max_chars=max_chars,
        overlap_chars=overlap_chars,
        topic=topic,
    )
    return len(chunks)


def process_pending_crawled_pages(limit: int = 500) -> dict[str, int]:
    """Extract and chunk all active crawled pages whose ExtractedContent hash is missing or stale."""
    pages = CrawledPage.objects.filter(is_active=True, crawl_status="crawled").exclude(raw_html="")[:limit]
    processed = 0
    total_chunks = 0
    for page in pages:
        chunks_created = process_crawled_page(page)
        processed += 1
        total_chunks += chunks_created
    return {"pages_processed": processed, "chunks_created": total_chunks}


def _upsert_and_process(
    url: str,
    wrapped_html: str,
    source_type: str,
    topic: str,
    now,
) -> tuple[bool, int]:
    new_hash = hash_text(wrapped_html)
    url_h = hash_text(url)
    existing = CrawledPage.objects.filter(url_hash=url_h).first()
    if existing and existing.content_hash == new_hash and existing.chunks.filter(is_active=True).exists():
        return False, 0
    page, _ = CrawledPage.objects.update_or_create(
        url_hash=url_h,
        defaults={
            "url": url[:700],
            "canonical_url": url[:700],
            "domain": "skiltrix.ascentracoresolutions.com",
            "source_type": source_type,
            "http_status": 200,
            "crawl_status": "crawled",
            "content_hash": new_hash,
            "raw_html": wrapped_html,
            "last_crawled_at": now,
            "is_active": True,
        },
    )
    cnt = process_crawled_page(page, topic=topic)
    return True, cnt


def sync_local_skiltrix_sources(base_domain: str = "https://skiltrix.ascentracoresolutions.com") -> dict[str, int]:
    """
    Directly sync published CmsPage, TutorialLesson, Courses, Videos,
    PracticeProblem, BlogPost, Tutorial, and FAQ records from MySQL into
    CrawledPage -> ExtractedContent -> KnowledgeChunk using content_hash.
    """
    from cms.models import FAQ, BlogPost, Tutorial
    from skiltrix.cms_models import CmsPage
    from skiltrix.models import CodingProblems, Courses, Videos
    from skiltrix.tutorial_models import TutorialLesson

    base = base_domain.rstrip("/")
    synced = 0
    unchanged = 0
    chunks_created = 0
    now = timezone.now()
    generated_root = Path(settings.BASE_DIR).parent / "skiltrix" / "src" / "generated-courses"

    # 1. CMS Course Pages (draft_html or compiled TSX file on disk)
    for cp in CmsPage.objects.select_related("course").filter(status="published"):
        url = f"{base}{cp.url_path}" if cp.url_path.startswith("/") else f"{base}/{cp.url_path}"
        html_body = (cp.draft_html or "").strip()
        if not html_body and cp.file_path:
            tsx_file = generated_root / cp.file_path.lstrip("/\\")
            if tsx_file.is_file():
                html_body = tsx_file.read_text(encoding="utf-8", errors="ignore")
        if not html_body:
            continue
        wrapped_html = (
            f"<html><head><title>{cp.seo_title or cp.title}</title>"
            f"<meta name='description' content='{cp.seo_description}'></head>"
            f"<body><main><h1>{cp.title}</h1>{html_body}</main></body></html>"
        )
        changed, cnt = _upsert_and_process(url, wrapped_html, "cms_page", cp.course.title if cp.course else cp.title, now)
        if changed:
            synced += 1
            chunks_created += cnt
        else:
            unchanged += 1

    # 2. Structured Tutorial Lessons
    for lesson in TutorialLesson.objects.select_related("track", "module").all():
        url = f"{base}/tutorials/{lesson.track_id}/{lesson.slug}"
        code_blocks_html = ""
        if lesson.syntax_code:
            code_blocks_html += f"<pre><code class='language-{lesson.track_id}'>{lesson.syntax_code}</code></pre>"
        for ex in (lesson.code_examples or []):
            if isinstance(ex, dict) and ex.get("code"):
                ex_exp = f"<p>{ex.get('explanation', '')}</p>" if ex.get("explanation") else ""
                code_blocks_html += f"{ex_exp}<pre><code class='language-{lesson.track_id}'>{ex['code']}</code></pre>"

        wrapped_html = (
            f"<html><head><title>{lesson.meta_title or lesson.title}</title>"
            f"<meta name='description' content='{lesson.meta_description}'></head>"
            f"<body><main><h1>{lesson.title}</h1><p>{lesson.explanation}</p>{code_blocks_html}</main></body></html>"
        )
        changed, cnt = _upsert_and_process(url, wrapped_html, "tutorial", lesson.track.title if lesson.track else lesson.title, now)
        if changed:
            synced += 1
            chunks_created += cnt
        else:
            unchanged += 1

    # 3. Courses & Videos
    for course in Courses.objects.all():
        url = f"{base}/courses/{course.course_id}"
        inst = getattr(course, "instructor_name", "") or getattr(course, "instructor", "") or "SkilTrix Faculty"
        wrapped_html = (
            f"<html><head><title>{course.name} | SkilTrix Course</title></head>"
            f"<body><main><h1>{course.name}</h1><p>Category: {course.type or 'Programming'}. "
            f"Instructor: {inst}.</p></main></body></html>"
        )
        changed, cnt = _upsert_and_process(url, wrapped_html, "web", course.type or course.name, now)
        if changed:
            synced += 1
            chunks_created += cnt
        else:
            unchanged += 1

    for vid in Videos.objects.select_related("course").all():
        url = f"{base}/videos?video_id={vid.video_id}"
        notes_html = f"<p>{vid.lesson_notes}</p>" if getattr(vid, "lesson_notes", "") else ""
        code_html = ""
        if getattr(vid, "code_snippet", ""):
            lang = getattr(vid, "code_language", "") or "text"
            code_html = f"<pre><code class='language-{lang}'>{vid.code_snippet}</code></pre>"
        wrapped_html = (
            f"<html><head><title>{vid.title} | SkilTrix Video</title></head>"
            f"<body><main><h1>{vid.title}</h1><p>{vid.description or ''}</p>{notes_html}{code_html}</main></body></html>"
        )
        topic = vid.course.name if vid.course else vid.title
        changed, cnt = _upsert_and_process(url, wrapped_html, "web", topic, now)
        if changed:
            synced += 1
            chunks_created += cnt
        else:
            unchanged += 1

    # 4. Practice Problems
    for prob in CodingProblems.objects.all():
        url = f"{base}/practice"
        topics_str = ", ".join(prob.topics) if isinstance(prob.topics, list) else str(prob.topics or "")
        wrapped_html = (
            f"<html><head><title>{prob.title} | SkilTrix Practice</title></head>"
            f"<body><main><h1>{prob.title}</h1><p>Difficulty: {prob.difficulty}. Topics: {topics_str}.</p>"
            f"<p>{prob.description or ''}</p></main></body></html>"
        )
        changed, cnt = _upsert_and_process(f"{url}#{prob.problem_id}", wrapped_html, "web", topics_str or prob.title, now)
        if changed:
            synced += 1
            chunks_created += cnt
        else:
            unchanged += 1

    # 5. CMS BlogPosts & Tutorials
    for post in BlogPost.objects.filter(status="published"):
        url = f"{base}/blog/{post.slug}"
        wrapped_html = (
            f"<html><head><title>{post.meta_title or post.title}</title></head>"
            f"<body><main><h1>{post.title}</h1><p>{post.excerpt}</p><div>{post.content}</div></main></body></html>"
        )
        changed, cnt = _upsert_and_process(url, wrapped_html, "web", post.title, now)
        if changed:
            synced += 1
            chunks_created += cnt
        else:
            unchanged += 1

    for tut in Tutorial.objects.filter(status="published"):
        url = f"{base}/tutorials/{tut.slug}"
        wrapped_html = (
            f"<html><head><title>{tut.meta_title or tut.title}</title></head>"
            f"<body><main><h1>{tut.title}</h1><div>{tut.content}</div></main></body></html>"
        )
        changed, cnt = _upsert_and_process(url, wrapped_html, "tutorial", tut.title, now)
        if changed:
            synced += 1
            chunks_created += cnt
        else:
            unchanged += 1

    # 6. Published FAQs
    faqs = list(FAQ.objects.filter(is_published=True))
    if faqs:
        faq_url = f"{base}/faq"
        dl_items = "".join(f"<dt>{f.question}</dt><dd>{f.answer}</dd>" for f in faqs)
        wrapped_html = f"<html><head><title>SkilTrix FAQs</title></head><body><main><h1>Frequently Asked Questions</h1><dl>{dl_items}</dl></main></body></html>"
        changed, cnt = _upsert_and_process(faq_url, wrapped_html, "faq", "FAQ", now)
        if changed:
            synced += 1
            chunks_created += cnt
        else:
            unchanged += 1

    return {"synced": synced, "unchanged": unchanged, "chunks_created": chunks_created}
