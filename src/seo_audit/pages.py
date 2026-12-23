"""Checks for a single HTML page. Pure functions: HTML in, findings out."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any, Literal
from urllib.parse import urldefrag, urljoin, urlparse

from bs4 import BeautifulSoup

TITLE_RANGE = (15, 60)
DESCRIPTION_RANGE = (50, 160)
THIN_WORDS = 120  # pages with less body text than this rarely rank for anything
SLOW_MS = 800
HEAVY_BYTES = 250_000

Severity = Literal["error", "warning", "notice"]
SEVERITIES: tuple[Severity, ...] = ("error", "warning", "notice")
# How much one finding takes off a page's 100-point health score.
PENALTY: dict[Severity, int] = {"error": 20, "warning": 7, "notice": 2}


@dataclass
class Finding:
    code: str
    severity: Severity
    message: str


@dataclass
class PageReport:
    url: str
    status: int
    title: str | None = None
    description: str | None = None
    canonical: str | None = None
    noindex: bool = False
    h1: list[str] = field(default_factory=list)
    images_without_alt: int = 0
    lang: str | None = None
    viewport: bool = False
    word_count: int = 0
    open_graph: dict[str, str] = field(default_factory=dict)
    structured_data: list[str] = field(default_factory=list)  # schema.org types found in JSON-LD
    structured_data_errors: int = 0
    hreflang: dict[str, str] = field(default_factory=dict)
    response_ms: int | None = None
    size_bytes: int = 0
    depth: int | None = None  # clicks from the start page; None if no crawled page links to it
    inlinks: int = 0
    in_sitemap: bool = False
    links: list[str] = field(default_factory=list)
    findings: list[Finding] = field(default_factory=list)

    @property
    def h1_count(self) -> int:
        return len(self.h1)

    @property
    def issues(self) -> list[str]:
        return [f.message for f in self.findings]

    @property
    def indexable(self) -> bool:
        return self.status < 300 and not self.noindex and not self.canonical_elsewhere

    @property
    def canonical_elsewhere(self) -> bool:
        return bool(self.canonical) and normalise(self.canonical or "") != normalise(self.url)

    @property
    def score(self) -> int:
        return max(0, 100 - sum(PENALTY[f.severity] for f in self.findings))

    def add(self, code: str, severity: Severity, message: str) -> None:
        self.findings.append(Finding(code, severity, message))


def normalise(url: str) -> str:
    """Drops the fragment and a trailing slash on bare hosts, so the same page counts once."""
    url, _ = urldefrag(url)
    parts = urlparse(url)
    if parts.path == "":
        url = url + "/"
    return url


def _schema_types(node: Any) -> list[str]:
    """The @type values in a JSON-LD document, including those inside @graph."""
    if isinstance(node, list):
        return [t for item in node for t in _schema_types(item)]
    if not isinstance(node, dict):
        return []
    found = node.get("@type")
    types = [found] if isinstance(found, str) else [t for t in found or [] if isinstance(t, str)]
    return types + _schema_types(node.get("@graph", []))


def analyse(
    url: str,
    status: int,
    html: str,
    headers: dict[str, str] | None = None,
    response_ms: int | None = None,
) -> PageReport:
    headers = {k.lower(): v for k, v in (headers or {}).items()}
    soup = BeautifulSoup(html, "html.parser")
    report = PageReport(url=url, status=status, response_ms=response_ms, size_bytes=len(html.encode()))

    title_tag = soup.find("title")
    report.title = title_tag.get_text(strip=True) if title_tag else None
    desc = soup.find("meta", attrs={"name": "description"})
    report.description = str(desc.get("content", "")).strip() if desc else None
    canonical = soup.find("link", rel="canonical")
    report.canonical = urljoin(url, str(canonical["href"])) if canonical and canonical.get("href") else None
    robots = soup.find("meta", attrs={"name": "robots"})
    robots_value = (str(robots.get("content", "")) if robots else "") + "," + headers.get("x-robots-tag", "")
    report.noindex = "noindex" in robots_value.lower()
    report.h1 = [h.get_text(" ", strip=True) for h in soup.find_all("h1")]
    report.images_without_alt = sum(1 for img in soup.find_all("img") if not str(img.get("alt", "")).strip())
    html_tag = soup.find("html")
    report.lang = str(html_tag.get("lang", "")).strip() or None if html_tag else None
    report.viewport = soup.find("meta", attrs={"name": "viewport"}) is not None
    for meta in soup.find_all("meta", attrs={"property": re.compile(r"^og:")}):
        report.open_graph[str(meta["property"])] = str(meta.get("content", ""))
    for link in soup.find_all("link", rel="alternate", hreflang=True, href=True):
        report.hreflang[str(link["hreflang"]).lower()] = normalise(urljoin(url, str(link["href"])))

    for script in soup.find_all("script", type="application/ld+json"):
        try:
            report.structured_data += _schema_types(json.loads(script.get_text() or ""))
        except ValueError:
            report.structured_data_errors += 1

    for tag in soup(["script", "style", "noscript", "template"]):
        tag.decompose()
    body = soup.find("body")
    report.word_count = len(re.findall(r"\w+", body.get_text(" ") if body else ""))

    base = url
    if (base_tag := soup.find("base")) and base_tag.get("href"):
        base = urljoin(url, str(base_tag["href"]))
    for a in soup.find_all("a", href=True):
        href = str(a["href"]).strip()
        if href.startswith(("mailto:", "tel:", "javascript:", "#")):
            continue
        report.links.append(normalise(urljoin(base, href)))

    page_findings(report)
    return report


def page_findings(r: PageReport) -> None:
    """Adds the findings that need only this page. Site-wide ones come from the crawler."""
    if r.status >= 400:
        r.add("http_error", "error", f"HTTP {r.status}")
        return
    if not r.title:
        r.add("title_missing", "error", "Missing <title>")
    elif not TITLE_RANGE[0] <= len(r.title) <= TITLE_RANGE[1]:
        r.add(
            "title_length",
            "warning",
            f"Title is {len(r.title)} characters (aim for {TITLE_RANGE[0]}-{TITLE_RANGE[1]})",
        )
    if not r.description:
        r.add("description_missing", "warning", "Missing meta description")
    elif not DESCRIPTION_RANGE[0] <= len(r.description) <= DESCRIPTION_RANGE[1]:
        r.add(
            "description_length",
            "notice",
            f"Meta description is {len(r.description)} characters "
            f"(aim for {DESCRIPTION_RANGE[0]}-{DESCRIPTION_RANGE[1]})",
        )
    if r.h1_count == 0:
        r.add("h1_missing", "warning", "No <h1>")
    elif r.h1_count > 1:
        r.add("h1_multiple", "notice", f"{r.h1_count} <h1> tags")
    if r.canonical_elsewhere:
        r.add("canonical_elsewhere", "warning", f"Canonical points elsewhere: {r.canonical}")
    if r.noindex:
        r.add("noindex", "warning", "noindex")
    if r.images_without_alt:
        r.add("image_alt", "warning", f"{r.images_without_alt} image(s) without alt text")
    if r.structured_data_errors:
        r.add(
            "structured_data_invalid",
            "error",
            f"{r.structured_data_errors} JSON-LD block(s) that aren't valid JSON",
        )
    if not r.viewport:
        r.add("viewport_missing", "warning", "No viewport meta tag, so phones show the desktop layout")
    if not r.lang:
        r.add("lang_missing", "notice", "No lang attribute on <html>")
    if r.word_count < THIN_WORDS:
        r.add("thin_content", "notice", f"Only {r.word_count} words of text")
    if not r.open_graph.get("og:title") or not r.open_graph.get("og:image"):
        r.add("open_graph_missing", "notice", "No Open Graph title and image for link previews")
    if r.response_ms is not None and r.response_ms > SLOW_MS:
        r.add("slow", "warning", f"Took {r.response_ms} ms to respond")
    if r.size_bytes > HEAVY_BYTES:
        r.add("heavy", "notice", f"HTML is {r.size_bytes // 1000} KB")
