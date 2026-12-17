import os
import time
import xml.etree.ElementTree as ET
from collections import deque
from typing import Callable, Iterable, Optional
from urllib.parse import urljoin, urlparse, urlunparse
from urllib.robotparser import RobotFileParser

import requests
from bs4 import BeautifulSoup
from django.utils import timezone

from .models import CrawlJob, CrawledPage, hash_text


DEFAULT_ALLOWED_DOMAINS = (
    "skiltrix.ascentracoresolutions.com",
    "ascentracoresolutions.com",
    "www.ascentracoresolutions.com",
    "localhost",
    "127.0.0.1",
)

EXCLUDED_PATH_PREFIXES = (
    "/admin",
    "/login",
    "/signin",
    "/signup",
    "/logout",
    "/profile",
    "/accounts",
    "/dashboard",
    "/api/",
    "/apps/",
    "/auth/",
    "/notifications",
    "/settings",
    "/checkout",
    "/payments",
)

IGNORED_EXTENSIONS = (
    ".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp", ".ico",
    ".css", ".js", ".map", ".woff", ".woff2", ".ttf", ".eot",
    ".mp4", ".mp3", ".webm", ".zip", ".tar", ".gz", ".pdf",
)


def get_allowed_domains() -> set[str]:
    env_domains = os.getenv("SKILTRIX_AI_ALLOWED_DOMAINS", "")
    extra = [d.strip().lower() for d in env_domains.split(",") if d.strip()]
    return set(DEFAULT_ALLOWED_DOMAINS) | set(extra)


def normalize_url(raw_url: str, base_url: str = "") -> str:
    joined = urljoin(base_url, raw_url.strip()) if base_url else raw_url.strip()
    parsed = urlparse(joined)
    if parsed.scheme not in ("http", "https"):
        return ""
    path = parsed.path or "/"
    if path != "/" and path.endswith("/"):
        path = path[:-1]
    return urlunparse((parsed.scheme.lower(), parsed.netloc.lower(), path, "", "", ""))


def is_url_allowed(url: str, allowed_domains: Optional[set[str]] = None) -> bool:
    if not url:
        return False
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    domains = allowed_domains or get_allowed_domains()
    if host not in domains:
        return False
    path_lower = (parsed.path or "/").lower()
    if any(path_lower.startswith(prefix) for prefix in EXCLUDED_PATH_PREFIXES):
        return False
    if any(path_lower.endswith(ext) for ext in IGNORED_EXTENSIONS):
        return False
    return True


class SkilTrixWebsiteCrawler:
    """
    Domain-restricted, robots.txt-compliant, incremental crawler for SkilTrix educational pages.
    """

    def __init__(
        self,
        base_url: str = "https://skiltrix.ascentracoresolutions.com",
        allowed_domains: Optional[set[str]] = None,
        rate_limit_seconds: float = 0.2,
        max_pages: int = 600,
        timeout: int = 15,
        use_playwright: bool = False,
        http_get: Optional[Callable[..., requests.Response]] = None,
    ):
        self.base_url = normalize_url(base_url) or "https://skiltrix.ascentracoresolutions.com"
        self.allowed_domains = allowed_domains or get_allowed_domains()
        self.rate_limit_seconds = max(0.0, rate_limit_seconds)
        self.max_pages = max(1, max_pages)
        self.timeout = timeout
        self.use_playwright = use_playwright
        self.session = requests.Session()
        self.session.headers.update({
            "User-Agent": "SkilTrixAI-Crawler/1.0 (+https://skiltrix.ascentracoresolutions.com)"
        })
        self._http_get = http_get or self.session.get
        self._robots_cache: dict[str, RobotFileParser] = {}

    def _get_robot_parser(self, url: str) -> RobotFileParser:
        parsed = urlparse(url)
        origin = f"{parsed.scheme}://{parsed.netloc}"
        if origin in self._robots_cache:
            return self._robots_cache[origin]
        rp = RobotFileParser()
        robots_url = f"{origin}/robots.txt"
        try:
            resp = self._http_get(robots_url, timeout=self.timeout)
            if resp.status_code == 200 and resp.text:
                rp.parse(resp.text.splitlines())
            else:
                rp.allow_all = True
        except Exception:
            rp.allow_all = True
        self._robots_cache[origin] = rp
        return rp

    def can_fetch(self, url: str) -> bool:
        if not is_url_allowed(url, self.allowed_domains):
            return False
        rp = self._get_robot_parser(url)
        return rp.can_fetch("SkilTrixAI-Crawler", url)

    def discover_from_sitemap(self, sitemap_url: Optional[str] = None) -> list[str]:
        target = sitemap_url or f"{self.base_url.rstrip('/')}/sitemap.xml"
        discovered: list[str] = []
        visited_sitemaps: set[str] = set()
        queue: deque[str] = deque([target])

        while queue:
            sm_url = queue.popleft()
            if sm_url in visited_sitemaps:
                continue
            visited_sitemaps.add(sm_url)
            try:
                resp = self._http_get(sm_url, timeout=self.timeout)
                if resp.status_code != 200 or not resp.text:
                    continue
                root = ET.fromstring(resp.text)
                tag_name = root.tag.lower()
                if tag_name.endswith("sitemapindex"):
                    for loc in root.findall(".//{*}loc"):
                        if loc.text:
                            child_sm = loc.text.strip()
                            if urlparse(child_sm).hostname and (urlparse(child_sm).hostname or "").lower() in self.allowed_domains:
                                queue.append(child_sm)
                else:
                    for loc in root.findall(".//{*}loc"):
                        if loc.text:
                            norm = normalize_url(loc.text.strip())
                            if is_url_allowed(norm, self.allowed_domains):
                                discovered.append(norm)
            except Exception:
                continue

        return list(dict.fromkeys(discovered))

    def _fetch_html(self, url: str) -> tuple[int, str, dict]:
        resp = self._http_get(url, timeout=self.timeout)
        html = resp.text or ""
        headers = dict(resp.headers or {})

        if self.use_playwright and resp.status_code == 200:
            soup = BeautifulSoup(html, "lxml")
            text_len = len(soup.get_text(" ", strip=True))
            if text_len < 120:
                try:
                    from playwright.sync_api import sync_playwright  # type: ignore

                    with sync_playwright() as p:
                        browser = p.chromium.launch(headless=True)
                        page = browser.new_page()
                        page.goto(url, wait_until="networkidle", timeout=self.timeout * 1000)
                        html = page.content()
                        browser.close()
                except Exception:
                    pass

        return resp.status_code, html, headers

    def extract_internal_links(self, html: str, page_url: str) -> list[str]:
        soup = BeautifulSoup(html or "", "lxml")
        links: list[str] = []
        for a in soup.find_all("a", href=True):
            norm = normalize_url(a["href"], page_url)
            if is_url_allowed(norm, self.allowed_domains):
                links.append(norm)
        return list(dict.fromkeys(links))

    def crawl(
        self,
        seed_urls: Optional[Iterable[str]] = None,
        job_type: str = "incremental",
        triggered_by=None,
    ) -> CrawlJob:
        job = CrawlJob.objects.create(
            job_type=job_type,
            status="running",
            base_url=self.base_url,
            triggered_by=triggered_by,
        )

        initial_urls: list[str] = []
        if seed_urls:
            for u in seed_urls:
                norm = normalize_url(u, self.base_url)
                if is_url_allowed(norm, self.allowed_domains):
                    initial_urls.append(norm)
        else:
            initial_urls.append(self.base_url)
            initial_urls.extend(self.discover_from_sitemap())

        queue: deque[str] = deque(dict.fromkeys(initial_urls))
        seen: set[str] = set()
        crawled_active_hashes: set[str] = set()

        try:
            while queue and len(seen) < self.max_pages:
                url = queue.popleft()
                if url in seen:
                    continue
                seen.add(url)
                job.discovered_count = len(seen)

                if not self.can_fetch(url):
                    job.skipped_count += 1
                    continue

                if self.rate_limit_seconds > 0 and len(seen) > 1:
                    time.sleep(self.rate_limit_seconds)

                url_h = hash_text(url)
                parsed = urlparse(url)
                domain = (parsed.hostname or "").lower()

                try:
                    status_code, html, headers = self._fetch_html(url)
                    now = timezone.now()

                    if status_code >= 400:
                        CrawledPage.objects.update_or_create(
                            url_hash=url_h,
                            defaults={
                                "url": url,
                                "domain": domain,
                                "source_type": "web",
                                "http_status": status_code,
                                "crawl_status": "removed" if status_code in (404, 410) else "failed",
                                "is_active": status_code not in (404, 410),
                                "last_crawled_at": now,
                                "error_message": f"HTTP {status_code}",
                            },
                        )
                        job.failed_count += 1
                        continue

                    new_hash = hash_text(html)
                    existing = CrawledPage.objects.filter(url_hash=url_h).first()
                    crawled_active_hashes.add(url_h)

                    # Discover internal links for breadth-first crawl
                    for link in self.extract_internal_links(html, url):
                        if link not in seen:
                            queue.append(link)

                    if existing and existing.content_hash == new_hash and existing.crawl_status in ("crawled", "unchanged"):
                        existing.http_status = status_code
                        existing.crawl_status = "unchanged"
                        existing.last_crawled_at = now
                        existing.is_active = True
                        existing.save(update_fields=["http_status", "crawl_status", "last_crawled_at", "is_active", "updated_at"])
                        job.unchanged_count += 1
                        continue

                    soup = BeautifulSoup(html, "lxml")
                    canonical_tag = soup.find("link", rel="canonical")
                    canonical_url = normalize_url(canonical_tag["href"], url) if canonical_tag and canonical_tag.get("href") else url

                    CrawledPage.objects.update_or_create(
                        url_hash=url_h,
                        defaults={
                            "url": url,
                            "canonical_url": canonical_url[:700],
                            "domain": domain,
                            "source_type": "web",
                            "http_status": status_code,
                            "crawl_status": "crawled",
                            "content_hash": new_hash,
                            "raw_html": html,
                            "etag": str(headers.get("ETag", ""))[:255],
                            "last_modified_header": str(headers.get("Last-Modified", ""))[:255],
                            "last_crawled_at": now,
                            "error_message": "",
                            "is_active": True,
                        },
                    )
                    job.crawled_count += 1
                    if existing:
                        job.updated_count += 1

                except Exception as exc:
                    CrawledPage.objects.update_or_create(
                        url_hash=url_h,
                        defaults={
                            "url": url,
                            "domain": domain,
                            "source_type": "web",
                            "crawl_status": "failed",
                            "last_crawled_at": timezone.now(),
                            "error_message": str(exc)[:1000],
                        },
                    )
                    job.failed_count += 1

            # On full web crawl, deactivate web pages no longer present
            if job_type == "full" and crawled_active_hashes:
                CrawledPage.objects.filter(source_type="web", is_active=True).exclude(
                    url_hash__in=crawled_active_hashes
                ).update(crawl_status="removed", is_active=False)

            job.status = "completed"
            job.finished_at = timezone.now()
            job.log_summary = (
                f"Discovered={job.discovered_count}, Crawled={job.crawled_count}, "
                f"Unchanged={job.unchanged_count}, Updated={job.updated_count}, "
                f"Failed={job.failed_count}, Skipped={job.skipped_count}"
            )
            job.save()
        except Exception as exc:
            job.status = "failed"
            job.finished_at = timezone.now()
            job.log_summary = str(exc)[:2000]
            job.save()

        return job
