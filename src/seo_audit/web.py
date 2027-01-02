"""Fetching: one request at a time, with every redirect, size and failure accounted for."""

from __future__ import annotations

import asyncio
import re
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from urllib.parse import urljoin

import httpx

from . import __version__

USER_AGENT = f"seo-audit-cli/{__version__} (+https://github.com/csjony/seo-audit-cli)"
REDIRECT_CODES = frozenset({301, 302, 303, 307, 308})
MAX_HOPS = 10
MAX_BYTES = 10_000_000  # enough for any page or an unpacked sitemap; a video linked as a page is not read
RETRY_CODES = frozenset({429, 503})
MAX_WAIT = 30.0  # longest a site's Retry-After can hold the crawl up

# What httpx raises for a page that can't be fetched. InvalidURL is not an HTTPError.
FAILURES = (httpx.HTTPError, httpx.InvalidURL, ValueError)


@dataclass
class Fetched:
    url: str  # where the chain ended
    status: int  # 0: no answer; -1: a redirect loop, or more hops than a browser follows
    headers: dict[str, str] = field(default_factory=dict)
    content: bytes = b""
    encoding: str = "utf-8"
    hops: list[str] = field(default_factory=list)  # the URLs that redirected on the way
    blocked: bool = False  # the chain led to a URL the crawler may not open
    ms: int = 0  # how long the last request took

    @property
    def text(self) -> str:
        return self.content.decode(self.encoding, errors="replace")


def _encoding(headers: httpx.Headers, content: bytes) -> str:
    """The charset from the header, or from the page's own <meta>, as browsers do."""
    declared = re.search(r"charset=[\"']?([\w.:-]+)", headers.get("content-type", ""), re.IGNORECASE)
    meta = re.search(rb"<meta[^>]{0,200}?charset=[\"']?([\w.:-]+)", content[:4096], re.IGNORECASE)
    name = declared.group(1) if declared else meta.group(1).decode("ascii", "replace") if meta else "utf-8"
    try:
        b"".decode(name)
        return name
    except (LookupError, UnicodeError):
        return "utf-8"


Wanted = Callable[[str], bool]


async def _once(client: httpx.AsyncClient, url: str, wanted: Wanted) -> Fetched:
    started = time.monotonic()
    async with client.stream("GET", url, follow_redirects=False) as resp:
        out = Fetched(url, resp.status_code, {k.lower(): v for k, v in resp.headers.items()})
        # A body nobody reads is left alone: it may be a large download.
        if resp.status_code not in REDIRECT_CODES and wanted(out.headers.get("content-type", "")):
            content = bytearray()
            async for chunk in resp.aiter_bytes():
                content += chunk
                if len(content) >= MAX_BYTES:
                    break
            out.content = bytes(content[:MAX_BYTES])
            out.encoding = _encoding(resp.headers, out.content)
    out.ms = round((time.monotonic() - started) * 1000)
    return out


async def get(client: httpx.AsyncClient, url: str, wanted: Wanted, retries: int = 2) -> Fetched:
    """One URL, no redirects. When the site asks for a pause this waits and tries again, or the
    crawl's own speed would show up as broken pages."""
    for attempt in range(retries + 1):
        try:
            got = await _once(client, url, wanted)
        except FAILURES:
            return Fetched(url, 0)
        if got.status not in RETRY_CODES or attempt == retries:
            break
        after = got.headers.get("retry-after", "")
        await asyncio.sleep(min(float(after) if after.isdigit() else 2.0**attempt, MAX_WAIT))
    return got


def next_hop(got: Fetched) -> str | None:
    """Where a redirect leads, or None when this is the end of the chain."""
    location = got.headers.get("location")
    if got.status not in REDIRECT_CODES or not location:
        return None
    try:
        return urljoin(got.url, location)
    except ValueError:
        return location  # unusable, and the next request says so


async def fetch(
    client: httpx.AsyncClient,
    url: str,
    *,
    wanted: Wanted = lambda _: True,
    allowed: Callable[[str], bool] = lambda _: True,
) -> Fetched:
    """A URL and its redirects, followed by hand so that none leads where `allowed` says no."""
    hops: list[str] = []
    while True:
        got = await get(client, url, wanted)
        got.hops = hops
        target = next_hop(got)
        if target is None:
            return got
        hops.append(url)
        url = target
        if url in hops or len(hops) > MAX_HOPS:
            return Fetched(url, -1, hops=hops)
        try:
            if not allowed(url):
                return Fetched(url, got.status, hops=hops, blocked=True)
        except ValueError:
            return Fetched(url, 0, hops=hops)  # not a URL at all
