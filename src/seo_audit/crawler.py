"""A polite same-site crawler: follows robots.txt, limits pages and requests at a time, reads the
sitemaps, then adds the findings that need the whole site (broken links, duplicates, orphans)."""

from __future__ import annotations

import asyncio
import html
import re
import time
import zlib
from collections import Counter, deque
from dataclasses import dataclass, field
from urllib.parse import urlsplit

import httpx

from .pages import SEVERITIES, PageReport, Severity, analyse, normalise, resolve
from .robots import Robots
from .web import MAX_BYTES, USER_AGENT, Fetched, fetch

DEEP = 3  # pages more clicks than this from the start page are hard for people and crawlers to reach


class CrawlError(Exception):
    """The site couldn't be crawled at all, so there is nothing to score."""


@dataclass
class CrawlResult:
    start_url: str = ""
    pages: list[PageReport] = field(default_factory=list)
    broken_links: list[tuple[str, str, int]] = field(default_factory=list)  # (from, to, status)
    duplicate_titles: dict[str, list[str]] = field(default_factory=dict)
    blocked_by_robots: list[str] = field(default_factory=list)
    redirects: dict[str, str] = field(default_factory=dict)  # internal URL -> where it ends up
    sitemap_url: str | None = None
    sitemap_urls: list[str] = field(default_factory=list)
    limit_reached: bool = False  # the site has more pages than the crawl was allowed to read
    seconds: float = 0.0

    @property
    def score(self) -> int:
        """The site's health score: the average of its pages' scores, out of 100."""
        scored = [p.score for p in self.pages]
        return round(sum(scored) / len(scored)) if scored else 100

    def counts(self) -> dict[Severity, int]:
        c: dict[Severity, int] = dict.fromkeys(SEVERITIES, 0)
        for p in self.pages:
            for f in p.findings:
                c[f.severity] += 1
        return c


def _is_html(content_type: str) -> bool:
    return "html" in content_type.lower()


async def crawl(
    start_url: str, max_pages: int = 200, concurrency: int = 5, client: httpx.AsyncClient | None = None
) -> CrawlResult:
    started = time.monotonic()
    own = httpx.AsyncClient(headers={"User-Agent": USER_AGENT}, timeout=15) if client is None else None
    try:
        result = await _crawl(own or client or httpx.AsyncClient(), start_url, max_pages, concurrency)
    finally:
        if own:
            await own.aclose()
    result.seconds = round(time.monotonic() - started, 2)
    return result


async def _crawl(client: httpx.AsyncClient, start_url: str, max_pages: int, concurrency: int) -> CrawlResult:
    start, first = await _open(client, start_url)
    host = urlsplit(start).netloc
    robots = await _robots(client, start)
    if not robots.allows(USER_AGENT, start):
        raise CrawlError(f"robots.txt doesn't allow crawling {start}")

    result = CrawlResult(start_url=start)
    result.sitemap_url, result.sitemap_urls = await _sitemaps(client, start, robots)
    seen: set[str] = {start}
    queue: asyncio.Queue[str] = asyncio.Queue()
    statuses: dict[str, int] = {}
    by_url: dict[str, PageReport] = {}
    delay = robots.delay(USER_AGENT)
    pace = asyncio.Lock()

    def on_site(url: str) -> bool:
        return urlsplit(url).netloc == host

    def enqueue(url: str) -> None:
        if url in seen or not on_site(url):
            return
        if len(seen) >= max_pages:
            result.limit_reached = True
            return
        seen.add(url)
        queue.put_nowait(url)

    async def visit(url: str) -> None:
        if not robots.allows(USER_AGENT, url):
            result.blocked_by_robots.append(url)
            return
        if url == start:
            got = first
        else:
            if delay:
                async with pace:
                    await asyncio.sleep(delay)
            got = await fetch(
                client, url, wanted=_is_html, allowed=lambda u: on_site(u) and robots.allows(USER_AGENT, u)
            )
        final = resolve(url, got.url) or got.url
        statuses[url] = got.status
        if got.hops and got.status >= 0 and final != url:
            result.redirects[url] = final
            if got.blocked:
                return  # it leads to another site, or to a page we may not open
            statuses[final] = got.status
            seen.add(final)
        if final in by_url or got.status <= 0 or not _is_html(got.headers.get("content-type", "")):
            return
        page = by_url[final] = analyse(final, got.status, got.text, got.headers, got.ms)
        page.size_bytes = len(got.content)
        for link in page.links:
            enqueue(link)

    async def worker() -> None:
        while True:
            url = await queue.get()
            await visit(url)
            queue.task_done()

    workers = [asyncio.create_task(worker()) for _ in range(concurrency)]
    try:
        queue.put_nowait(start)
        # First what a visitor can click to, then what only the sitemap knows: orphans, dead entries.
        for urls in ([], result.sitemap_urls):
            for url in urls:
                enqueue(url)
            finished = asyncio.create_task(queue.join())
            await asyncio.wait({finished, *workers}, return_when=asyncio.FIRST_COMPLETED)
            for w in workers:
                if w.done():
                    w.result()  # a worker only ever ends by failing: say why instead of waiting for ever
    finally:
        for w in workers:
            w.cancel()

    if not by_url:
        raise CrawlError(f"{start} isn't an HTML page")
    result.pages = sorted(by_url.values(), key=lambda p: p.url)
    _site_findings(result, statuses)
    return result


def _site_findings(result: CrawlResult, statuses: dict[str, int]) -> None:
    """Findings that need the whole crawl, each attached to the page that has to change."""
    pages = {p.url: p for p in result.pages}
    in_sitemap = set(result.sitemap_urls)

    # Links: broken targets, and links that go through a redirect.
    incoming: dict[str, set[str]] = {}  # final URL -> pages that link to it, directly or via a redirect
    for p in result.pages:
        if p.status >= 400:
            continue  # an error page's own links don't matter until the page is fixed
        for link in dict.fromkeys(p.links):
            incoming.setdefault(result.redirects.get(link, link), set()).add(p.url)
            status = statuses.get(link)
            if status is not None and (status <= 0 or status >= 400):
                result.broken_links.append((p.url, link, max(status, 0)))
                reason = {0: "no response", -1: "redirects in a loop"}.get(status, str(status))
                p.add("broken_link", "error", f"Links to a broken page: {link} ({reason})")
            elif link in result.redirects:
                p.add(
                    "links_to_redirect", "warning", f"Links to a redirect: {link} -> {result.redirects[link]}"
                )
    result.broken_links.sort()

    # Depth: clicks from the start page, by a breadth-first walk over the links.
    depth = {result.start_url: 0}
    todo = deque([result.start_url])
    while todo:
        url = todo.popleft()
        page = pages.get(url)
        for link in page.links if page else []:
            link = result.redirects.get(link, link)
            if link not in depth:
                depth[link] = depth[url] + 1
                todo.append(link)

    for p in result.pages:
        p.depth = depth.get(p.url)
        p.inlinks = len(incoming.get(p.url, set()) - {p.url})
        p.in_sitemap = p.url in in_sitemap
        if p.status >= 400:
            continue
        if p.depth is None and p.url != result.start_url:
            p.add("orphan", "warning", "No crawled page links here; only the sitemap knows it")
        elif p.depth is not None and p.depth > DEEP:
            p.add("deep", "notice", f"{p.depth} clicks from the start page")
        if result.sitemap_url and p.indexable and not p.in_sitemap:
            p.add("not_in_sitemap", "notice", "Indexable, but missing from the sitemap")
        if result.sitemap_url and p.in_sitemap and not p.indexable:
            p.add("sitemap_not_indexable", "warning", "In the sitemap, but not indexable here")
        for lang, target in p.hreflang.items():
            other = pages.get(target)
            if other and other.url != p.url and p.url not in other.hreflang.values():
                p.add(
                    "hreflang_no_return",
                    "warning",
                    f"hreflang {lang} points to {target}, which doesn't link back",
                )

    titles = Counter(p.title for p in result.pages if p.title and p.status < 400)
    result.duplicate_titles = {
        t: sorted(p.url for p in result.pages if p.title == t) for t, n in titles.items() if n > 1
    }
    for p in result.pages:
        if p.status < 400 and p.title in result.duplicate_titles:
            others = len(result.duplicate_titles[p.title]) - 1
            p.add("duplicate_title", "warning", f"Title also used on {others} other page(s)")
    descriptions = Counter(p.description for p in result.pages if p.description and p.status < 400)
    for p in result.pages:
        if p.description and descriptions[p.description] > 1:
            p.add(
                "duplicate_description",
                "notice",
                f"Meta description also used on {descriptions[p.description] - 1} other page(s)",
            )


async def _open(client: httpx.AsyncClient, start_url: str) -> tuple[str, Fetched]:
    """The start page, and its real address: "example.com" often turns out to be https://www.example.com/."""
    try:
        url = normalise(start_url if "://" in start_url else f"https://{start_url}")
    except ValueError as e:
        raise CrawlError(f"{start_url} isn't a URL") from e
    got = await fetch(client, url, wanted=_is_html)
    if got.status <= 0:
        raise CrawlError(f"{url} {'redirects in a loop' if got.status else 'gave no answer'}")
    return resolve(url, got.url) or url, Fetched(
        got.url, got.status, got.headers, got.content, got.encoding, ms=got.ms
    )


async def _robots(client: httpx.AsyncClient, start: str) -> Robots:
    """No robots.txt means everything may be crawled. One the site fails to serve means nothing may:
    search engines stop too, so that is the finding."""
    got = await fetch(client, resolve(start, "/robots.txt") or start)
    if got.status <= 0 or got.status == 429 or got.status >= 500:
        raise CrawlError(
            f"robots.txt answers {got.status if got.status > 0 else 'nothing'}, "
            "so neither this tool nor a search engine will crawl the site"
        )
    return Robots(got.text if got.status == 200 else "")


LOC = re.compile(r"<loc>\s*(?:<!\[CDATA\[)?\s*([^<\]\s]+)", re.IGNORECASE)
MAX_SITEMAPS = 50


async def _sitemaps(client: httpx.AsyncClient, start: str, robots: Robots) -> tuple[str | None, list[str]]:
    """Every sitemap named in robots.txt, or /sitemap.xml, and the ones those list in turn."""
    first: str | None = None
    todo = deque(u for s in robots.sitemaps or ["/sitemap.xml"] if (u := resolve(start, s)))
    done: set[str] = set()
    urls: dict[str, None] = {}
    while todo and len(done) < MAX_SITEMAPS:
        url = todo.popleft()
        if url in done:
            continue
        done.add(url)
        got = await fetch(client, url)
        if got.status != 200:
            continue
        text = _unzip(got.content).decode("utf-8", errors="replace")
        locs = [u for loc in LOC.findall(text) if (u := resolve(url, html.unescape(loc)))]
        if "<sitemapindex" in text:
            todo.extend(locs)
        elif "<urlset" in text:
            urls.update(dict.fromkeys(locs))
        else:
            continue  # a friendly "not found" page that answers 200
        first = first or url
    return first, list(urls)


def _unzip(content: bytes) -> bytes:
    if not content.startswith(b"\x1f\x8b"):
        return content
    try:
        return zlib.decompressobj(wbits=31).decompress(content, MAX_BYTES * 5)
    except zlib.error:
        return b""
