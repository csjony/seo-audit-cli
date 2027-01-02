"""Checks a site migration's redirect map: every old URL should 301 straight to its new URL."""

from __future__ import annotations

import asyncio
import csv
from dataclasses import dataclass
from pathlib import Path

import httpx

from .pages import resolve
from .web import MAX_HOPS, REDIRECT_CODES, USER_AGENT, get, next_hop


@dataclass
class RedirectCheck:
    source: str
    expected: str
    chain: list[tuple[str, int]]  # every hop: (url, status)
    problems: list[str]

    @property
    def ok(self) -> bool:
        return not self.problems


class MapError(ValueError):
    """The redirect map can't be read."""


def load_map(path: Path) -> list[tuple[str, str]]:
    """Reads a CSV with the old and the new URL in its first two columns. A header row is optional."""
    # Excel saves CSV with a byte order mark, and with semicolons in much of Europe.
    lines = path.read_text(encoding="utf-8-sig").splitlines()
    delimiter = ";" if lines and lines[0].count(";") > lines[0].count(",") else ","
    rows: list[tuple[str, str]] = []
    for number, row in enumerate(csv.reader(lines, delimiter=delimiter), 1):
        cells = [c.strip() for c in row]
        if not any(cells):
            continue
        if len(cells) >= 2 and all(c.startswith(("http://", "https://")) for c in cells[:2]):
            rows.append((cells[0], cells[1]))
        elif rows or number > 1:
            raise MapError(f"{path.name}, line {number}: needs two full URLs, the old one and the new one")
    if not rows:
        raise MapError(f"{path.name} has no redirects in it")
    return rows


async def follow(client: httpx.AsyncClient, url: str) -> list[tuple[str, int]]:
    """Follows redirects by hand, so every hop and status is recorded."""
    chain: list[tuple[str, int]] = []
    seen = {url}
    while True:
        got = await get(client, url, wanted=lambda _: False)
        chain.append((url, got.status))
        target = next_hop(got)
        if target is None or len(chain) > MAX_HOPS:
            return chain
        url = target
        if url in seen:
            chain.append((url, -1))  # loop
            return chain
        seen.add(url)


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
    if resolve(final_url, "") != resolve(expected, ""):
        problems.append(f"Ends at {final_url}, expected {expected}")
    if final_status in REDIRECT_CODES:
        problems.append(f"Gave up after {hops} hops")
    elif final_status != 200:
        problems.append(f"Final page answers {final_status}")
    return problems


async def check_map(
    rows: list[tuple[str, str]], concurrency: int = 10, client: httpx.AsyncClient | None = None
) -> list[RedirectCheck]:
    own = client is None
    client = client or httpx.AsyncClient(timeout=15, headers={"User-Agent": USER_AGENT})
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
