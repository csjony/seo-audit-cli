"""Checks for a single HTML page. Pure functions: HTML in, findings out."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any, Literal
from urllib.parse import urljoin, urlsplit, urlunsplit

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
        return self.canonical is not None and self.canonical != normalise(self.url)

    @property
    def score(self) -> int:
        return max(0, 100 - sum(PENALTY[f.severity] for f in self.findings))

    def add(self, code: str, severity: Severity, message: str) -> None:
        self.findings.append(Finding(code, severity, message))


DEFAULT_PORTS = {"http": 80, "https": 443}


def normalise(url: str) -> str:
    """One spelling for each page: no fragment, a lower-case host without its default port, and "/"
    for the start page. Raises ValueError for what isn't a URL, such as "https://[oops"."""
    parts = urlsplit(url.strip())
    host = parts.netloc.lower()
    if parts.port is not None and parts.port == DEFAULT_PORTS.get(parts.scheme):
        host = host.rpartition(":")[0]
    return urlunsplit((parts.scheme, host, parts.path or ("/" if host else ""), parts.query, ""))


def resolve(base: str, href: str) -> str | None:
    """A link's full URL, or None when it can't be one."""
    try:
        return normalise(urljoin(base, href.strip()))
    except ValueError:
        return None


def _meta(soup: BeautifulSoup, *names: str) -> list[str]:
    """The contents of <meta name="...">, whatever case the name is written in."""
    wanted = re.compile(f"^(?:{'|'.join(names)})$", re.IGNORECASE)
    return [str(tag.get("content", "")).strip() for tag in soup.find_all("meta", attrs={"name": wanted})]


def _keeps_out(robots: str) -> bool:
    """Whether a robots value says noindex to everyone. "otherbot: noindex" speaks to one crawler."""
    rules = {rule.strip().lower() for rule in robots.split(",")}
    return bool(rules & {"noindex", "none", "googlebot: noindex", "googlebot: none"})


def _words(text: str) -> int:
    """Words of text. Chinese and Japanese don't put spaces between them; two characters is usual."""
    cjk = len(re.findall(r"[\u3040-\u30ff\u3400-\u9fff]", text))
    return len(re.findall(r"\w+", re.sub(r"[\u3040-\u30ff\u3400-\u9fff]+", " ", text))) + cjk // 2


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

    # An inline <svg> can have a <title> of its own.
    title_tag = next((t for t in soup.find_all("title") if not t.find_parent("svg")), None)
    report.title = title_tag.get_text(" ", strip=True) if title_tag else None
    report.description = next(iter(_meta(soup, "description")), None)
    canonical = soup.find("link", rel="canonical")
    report.canonical = resolve(url, str(canonical["href"])) if canonical and canonical.get("href") else None
    report.noindex = any(
        map(_keeps_out, [*_meta(soup, "robots", "googlebot"), headers.get("x-robots-tag", "")])
    )
    report.h1 = [h.get_text(" ", strip=True) for h in soup.find_all("h1")]
    # alt="" is right for decoration: it tells a screen reader to skip the image.
    alts = [img.get("alt") for img in soup.find_all("img")]
    report.images_without_alt = sum(alt is None or (alt != "" and not str(alt).strip()) for alt in alts)
    html_tag = soup.find("html")
    report.lang = str(html_tag.get("lang", "")).strip() or None if html_tag else None
    report.viewport = bool(_meta(soup, "viewport"))
    for meta in soup.find_all("meta", attrs={"property": re.compile(r"^og:")}):
        report.open_graph[str(meta["property"])] = str(meta.get("content", ""))
    for link in soup.find_all("link", rel="alternate", hreflang=True, href=True):
        if target := resolve(url, str(link["href"])):
            report.hreflang[str(link["hreflang"]).lower()] = target

    for script in soup.find_all("script", type="application/ld+json"):
        try:
            report.structured_data += _schema_types(json.loads(script.get_text() or ""))
        except ValueError:
            report.structured_data_errors += 1

    for tag in soup(["script", "style", "noscript", "template"]):
        tag.decompose()
    body = soup.find("body")
    report.word_count = _words(body.get_text(" ")) if body else 0

    base = url
    if (base_tag := soup.find("base")) and base_tag.get("href"):
        base = resolve(url, str(base_tag["href"])) or url
    for a in soup.find_all("a", href=True):
        href = str(a["href"]).strip()
        target = None if href.startswith("#") else resolve(base, href)
        if target and target.startswith(("http://", "https://")):
            report.links.append(target)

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
