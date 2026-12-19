"""Checks a site migration's redirect map: every old URL should 301 straight to its new URL."""

from __future__ import annotations

import asyncio
import csv
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urljoin

import httpx

from .pages import normalise

MAX_HOPS = 10


@dataclass
class RedirectCheck:
    source: str
    expected: str
    chain: list[tuple[str, int]]  # every hop: (url, status)
    problems: list[str]

    @property
    def ok(self) -> bool:
        return not self.problems


def load_map(path: Path) -> list[tuple[str, str]]:
    """Reads a CSV with `from,to` columns (a header row is optional)."""
    rows: list[tuple[str, str]] = []
    with path.open(newline="", encoding="utf-8") as f:
        for row in csv.reader(f):
            if len(row) < 2 or not row[0].strip() or row[0].strip().lower() in ("from", "source", "old"):
                continue
            rows.append((row[0].strip(), row[1].strip()))
    return rows


async def follow(client: httpx.AsyncClient, url: str) -> list[tuple[str, int]]:
    """Follows redirects by hand, so every hop and status is recorded."""
    chain: list[tuple[str, int]] = []
    seen: set[str] = set()
    current = url
    for _ in range(MAX_HOPS):
        try:
            resp = await client.get(current, follow_redirects=False)
        except httpx.HTTPError:
            chain.append((current, 0))
            return chain
        chain.append((current, resp.status_code))
        location = resp.headers.get("location")
        if resp.status_code not in (301, 302, 303, 307, 308) or not location:
            return chain
        current = urljoin(current, location)
        if current in seen:
            chain.append((current, -1))  # loop
            return chain
        seen.add(current)
    return chain


def judge(source: str, expected: str, chain: list[tuple[str, int]]) -> list[str]:
    problems: list[str] = []
    first_status = chain[0][1]
    final_url, final_status = chain[-1]
    if final_status == -1:
        return ["Redirect loop"]
    if first_status == 0 or final_status == 0:
        return ["Request failed"]
    if first_status not in (301, 308):
        problems.append(
            f"Answers {first_status}, not a permanent redirect (301)"
            if first_status < 300 or first_status >= 400
            else f"Temporary redirect ({first_status}); use 301 so rankings move"
        )
    hops = len(chain) - 1
    if hops > 1:
        problems.append(f"Redirect chain of {hops} hops; point it straight at the new URL")
    if normalise(final_url) != normalise(expected):
        problems.append(f"Ends at {final_url}, expected {expected}")
    if final_status != 200:
        problems.append(f"Final page answers {final_status}")
    return problems


async def check_map(
    rows: list[tuple[str, str]], concurrency: int = 10, client: httpx.AsyncClient | None = None
) -> list[RedirectCheck]:
    own = client is None
    client = client or httpx.AsyncClient(timeout=15, headers={"User-Agent": "seo-audit-cli/0.1"})
    sem = asyncio.Semaphore(concurrency)

    async def one(src: str, dst: str) -> RedirectCheck:
        async with sem:
            chain = await follow(client, src)
        return RedirectCheck(src, dst, chain, judge(src, dst, chain))

    try:
        return list(await asyncio.gather(*(one(s, d) for s, d in rows)))
    finally:
        if own:
            await client.aclose()
