"""robots.txt as search engines read it (RFC 9309): wildcards, and the longest matching rule wins.

Python's own parser takes the first rule that matches and reads `*` and `$` as plain characters, so
"Disallow: /*?sort=" would not stop a crawler at all.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from urllib.parse import quote, unquote, urlsplit

MAX_DELAY = 10.0


@dataclass
class Group:
    agents: list[str] = field(default_factory=list)
    rules: list[tuple[bool, str]] = field(default_factory=list)  # (allow, path)
    delay: float | None = None


def _canonical(path: str) -> str:
    """One spelling for each path, whether or not its characters are percent-encoded."""
    return quote(unquote(path), safe="/?&=:;,@+$*!'()~%#[]")


class Robots:
    def __init__(self, text: str = "", *, closed: bool = False) -> None:
        self.closed = closed  # the site couldn't serve robots.txt, so nothing may be crawled
        self.sitemaps: list[str] = []
        self.groups: list[Group] = []
        open_group = False  # the last line named an agent, so another agent line joins its group
        for line in text.splitlines():
            key, sep, value = line.split("#", 1)[0].partition(":")
            key, value = key.strip().lower(), value.strip()
            if not sep:
                continue
            if key == "sitemap":
                self.sitemaps.append(value)
            elif key == "user-agent":
                if not open_group:
                    self.groups.append(Group())
                self.groups[-1].agents.append(value.lower())
                open_group = True
            elif self.groups:
                open_group = False
                if key in ("allow", "disallow") and value:
                    self.groups[-1].rules.append((key == "allow", _canonical(value)))
                elif key == "crawl-delay" and re.fullmatch(r"\d+(\.\d+)?", value):
                    self.groups[-1].delay = min(float(value), MAX_DELAY)

    def _groups_for(self, agent: str) -> list[Group]:
        token = agent.split("/")[0].lower()
        named = [g for g in self.groups if token in g.agents]
        return named or [g for g in self.groups if "*" in g.agents]

    def delay(self, agent: str) -> float:
        return max((g.delay or 0.0 for g in self._groups_for(agent)), default=0.0)

    def allows(self, agent: str, url: str) -> bool:
        if self.closed:
            return False
        parts = urlsplit(url)
        path = _canonical((parts.path or "/") + (f"?{parts.query}" if parts.query else ""))
        best = (0, True)
        for group in self._groups_for(agent):
            for allow, rule in group.rules:
                # On a tie the less strict rule wins, which True > False takes care of.
                if _matches(rule, path):
                    best = max(best, (len(rule), allow))
        return best[1]


def _matches(rule: str, path: str) -> bool:
    """Whether `path` starts with `rule`, where * is any run of characters and a last $ is the end."""
    anchored = rule.endswith("$")
    first, *rest = rule.removesuffix("$").split("*")
    if not path.startswith(first):
        return False
    at = len(first)
    for i, piece in enumerate(rest):
        if anchored and i == len(rest) - 1:
            return len(path) - len(piece) >= at and path.endswith(piece)
        found = path.find(piece, at)
        if found < 0:
            return False
        at = found + len(piece)
    return not anchored or at == len(path)
