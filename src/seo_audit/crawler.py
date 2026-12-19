"""A polite same-site crawler: follows robots.txt, limits pages and requests at a time."""

from __future__ import annotations

import asyncio
from collections import Counter
from dataclasses import dataclass, field
from urllib.parse import urlparse
from urllib.robotparser import RobotFileParser

import httpx

from .pages import PageReport, analyse, normalise

USER_AGENT = "seo-audit-cli/0.1 (+https://github.com/csjony/seo-audit-cli)"


@dataclass
class CrawlResult:
    pages: list[PageReport] = field(default_factory=list)
    broken_links: list[tuple[str, str, int]] = field(default_factory=list)  # (from, to, status)
    duplicate_titles: dict[str, list[str]] = field(default_factory=dict)
    blocked_by_robots: list[str] = field(default_factory=list)


async def crawl(
    start_url: str, max_pages: int = 200, concurrency: int = 5, client: httpx.AsyncClient | None = None
) -> CrawlResult:
    start = normalise(start_url)
    host = urlparse(start).netloc
    own_client = client is None
    client = client or httpx.AsyncClient(
        headers={"User-Agent": USER_AGENT}, timeout=15, follow_redirects=True, http2=False
    )
    robots = await _robots(client, start)
    result = CrawlResult()
    seen: set[str] = {start}
    queue: asyncio.Queue[str] = asyncio.Queue()
    queue.put_nowait(start)
    statuses: dict[str, int] = {}
    referrers: dict[str, set[str]] = {}
    sem = asyncio.Semaphore(concurrency)

    async def worker() -> None:
        while True:
            url = await queue.get()
            try:
                if not robots.can_fetch(USER_AGENT, url):
                    result.blocked_by_robots.append(url)
                    continue
                async with sem:
                    try:
                        resp = await client.get(url)
                    except httpx.HTTPError:
                        statuses[url] = 0
                        continue
                statuses[url] = resp.status_code
                if "html" not in resp.headers.get("content-type", ""):
                    continue
                page = analyse(str(resp.url), resp.status_code, resp.text, dict(resp.headers))
                page.url = url
                result.pages.append(page)
                for link in page.links:
                    referrers.setdefault(link, set()).add(url)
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

    for url, status in statuses.items():
        if status == 0 or status >= 400:
            for ref in sorted(referrers.get(url, set())):
                result.broken_links.append((ref, url, status))

    titles = Counter(p.title for p in result.pages if p.title and p.status < 400)
    result.duplicate_titles = {
        t: sorted(p.url for p in result.pages if p.title == t) for t, n in titles.items() if n > 1
    }
    result.pages.sort(key=lambda p: p.url)
    return result


async def _robots(client: httpx.AsyncClient, start: str) -> RobotFileParser:
    parts = urlparse(start)
    parser = RobotFileParser()
    try:
        resp = await client.get(f"{parts.scheme}://{parts.netloc}/robots.txt")
        parser.parse(resp.text.splitlines() if resp.status_code == 200 else [])
    except httpx.HTTPError:
        parser.parse([])
    return parser
