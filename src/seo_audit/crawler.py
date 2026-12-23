"""A polite same-site crawler: follows robots.txt, limits pages and requests at a time, reads the
sitemap, then adds the findings that need the whole site (broken links, duplicates, orphans)."""

from __future__ import annotations

import asyncio
import re
import time
from collections import Counter, deque
from dataclasses import dataclass, field
from urllib.parse import urlparse
from urllib.robotparser import RobotFileParser

import httpx

from .pages import SEVERITIES, PageReport, Severity, analyse, normalise

USER_AGENT = "seo-audit-cli/0.2 (+https://github.com/csjony/seo-audit-cli)"
DEEP = 3  # pages more clicks than this from the start page are hard for people and crawlers to reach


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


async def crawl(
    start_url: str, max_pages: int = 200, concurrency: int = 5, client: httpx.AsyncClient | None = None
) -> CrawlResult:
    started = time.monotonic()
    start = normalise(start_url)
    host = urlparse(start).netloc
    own_client = client is None
    client = client or httpx.AsyncClient(
        headers={"User-Agent": USER_AGENT}, timeout=15, follow_redirects=True, http2=False
    )
    robots = await _robots(client, start)
    result = CrawlResult(start_url=start)
    result.sitemap_url, result.sitemap_urls = await _sitemap(client, start, robots)

    seen: set[str] = {start}
    queue: asyncio.Queue[str] = asyncio.Queue()
    queue.put_nowait(start)
    # Pages only the sitemap knows about are crawled too, so orphans and dead entries show up.
    for url in result.sitemap_urls:
        if urlparse(url).netloc == host and url not in seen and len(seen) < max_pages:
            seen.add(url)
            queue.put_nowait(url)
    statuses: dict[str, int] = {}
    by_url: dict[str, PageReport] = {}
    sem = asyncio.Semaphore(concurrency)

    async def worker() -> None:
        while True:
            url = await queue.get()
            try:
                if not robots.can_fetch(USER_AGENT, url):
                    result.blocked_by_robots.append(url)
                    continue
                async with sem:
                    t0 = time.monotonic()
                    try:
                        resp = await client.get(url)
                    except httpx.HTTPError:
                        statuses[url] = 0
                        continue
                    ms = round((time.monotonic() - t0) * 1000)
                statuses[url] = resp.status_code
                final = normalise(str(resp.url))
                if resp.history and final != url:
                    result.redirects[url] = final
                    statuses[final] = resp.status_code
                    if final in by_url or urlparse(final).netloc != host:
                        continue
                    seen.add(final)
                if "html" not in resp.headers.get("content-type", ""):
                    continue
                page = analyse(final, resp.status_code, resp.text, dict(resp.headers), ms)
                if final in by_url:
                    continue
                by_url[final] = page
                for link in page.links:
                    if urlparse(link).netloc == host and link not in seen and len(seen) < max_pages:
                        seen.add(link)
                        queue.put_nowait(link)
            finally:
                queue.task_done()

    workers = [asyncio.create_task(worker()) for _ in range(concurrency)]
    await queue.join()
    for w in workers:
        w.cancel()
    if own_client:
        await client.aclose()

    result.pages = sorted(by_url.values(), key=lambda p: p.url)
    _site_findings(result, statuses)
    result.seconds = round(time.monotonic() - started, 2)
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
            if status is not None and (status == 0 or status >= 400):
                result.broken_links.append((p.url, link, status))
                p.add("broken_link", "error", f"Links to a broken page: {link} ({status or 'no response'})")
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


async def _robots(client: httpx.AsyncClient, start: str) -> RobotFileParser:
    parts = urlparse(start)
    parser = RobotFileParser()
    try:
        resp = await client.get(f"{parts.scheme}://{parts.netloc}/robots.txt")
        parser.parse(resp.text.splitlines() if resp.status_code == 200 else [])
    except httpx.HTTPError:
        parser.parse([])
    return parser


LOC = re.compile(r"<loc>\s*([^<\s]+)\s*</loc>", re.IGNORECASE)


async def _sitemap(
    client: httpx.AsyncClient, start: str, robots: RobotFileParser
) -> tuple[str | None, list[str]]:
    """The sitemap named in robots.txt, or /sitemap.xml. Follows one level of sitemap index."""
    parts = urlparse(start)
    candidates = robots.site_maps() or [f"{parts.scheme}://{parts.netloc}/sitemap.xml"]
    for url in candidates:
        try:
            resp = await client.get(url)
        except httpx.HTTPError:
            continue
        if resp.status_code != 200:
            continue
        locs = [normalise(x) for x in LOC.findall(resp.text)]
        urls: list[str] = []
        for loc in locs:
            if loc.endswith(".xml"):
                try:
                    child = await client.get(loc)
                except httpx.HTTPError:
                    continue
                if child.status_code == 200:
                    urls += [normalise(x) for x in LOC.findall(child.text)]
            else:
                urls.append(loc)
        return url, list(dict.fromkeys(urls))
    return None, []
