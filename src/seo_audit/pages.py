"""Checks for a single HTML page. Pure functions: HTML in, findings out."""

from __future__ import annotations

from dataclasses import dataclass, field
from urllib.parse import urldefrag, urljoin, urlparse

from bs4 import BeautifulSoup

TITLE_RANGE = (15, 60)
DESCRIPTION_RANGE = (50, 160)


@dataclass
class PageReport:
    url: str
    status: int
    title: str | None = None
    description: str | None = None
    canonical: str | None = None
    noindex: bool = False
    h1_count: int = 0
    images_without_alt: int = 0
    links: list[str] = field(default_factory=list)
    issues: list[str] = field(default_factory=list)


def normalise(url: str) -> str:
    """Drops the fragment and a trailing slash on bare hosts, so the same page counts once."""
    url, _ = urldefrag(url)
    parts = urlparse(url)
    if parts.path == "":
        url = url + "/"
    return url


def analyse(url: str, status: int, html: str, headers: dict[str, str] | None = None) -> PageReport:
    headers = {k.lower(): v for k, v in (headers or {}).items()}
    soup = BeautifulSoup(html, "html.parser")
    report = PageReport(url=url, status=status)

    title_tag = soup.find("title")
    report.title = title_tag.get_text(strip=True) if title_tag else None
    desc = soup.find("meta", attrs={"name": "description"})
    report.description = str(desc.get("content", "")).strip() if desc else None
    canonical = soup.find("link", rel="canonical")
    report.canonical = urljoin(url, str(canonical["href"])) if canonical and canonical.get("href") else None
    robots = soup.find("meta", attrs={"name": "robots"})
    robots_value = (str(robots.get("content", "")) if robots else "") + "," + headers.get("x-robots-tag", "")
    report.noindex = "noindex" in robots_value.lower()
    report.h1_count = len(soup.find_all("h1"))
    report.images_without_alt = sum(1 for img in soup.find_all("img") if not str(img.get("alt", "")).strip())

    base = url
    if (base_tag := soup.find("base")) and base_tag.get("href"):
        base = urljoin(url, str(base_tag["href"]))
    for a in soup.find_all("a", href=True):
        href = str(a["href"]).strip()
        if href.startswith(("mailto:", "tel:", "javascript:", "#")):
            continue
        report.links.append(normalise(urljoin(base, href)))

    report.issues = issues_for(report)
    return report


def issues_for(r: PageReport) -> list[str]:
    issues: list[str] = []
    if r.status >= 400:
        issues.append(f"HTTP {r.status}")
        return issues
    if not r.title:
        issues.append("Missing <title>")
    elif not TITLE_RANGE[0] <= len(r.title) <= TITLE_RANGE[1]:
        issues.append(f"Title is {len(r.title)} characters (aim for {TITLE_RANGE[0]}-{TITLE_RANGE[1]})")
    if not r.description:
        issues.append("Missing meta description")
    elif not DESCRIPTION_RANGE[0] <= len(r.description) <= DESCRIPTION_RANGE[1]:
        issues.append(
            f"Meta description is {len(r.description)} characters "
            f"(aim for {DESCRIPTION_RANGE[0]}-{DESCRIPTION_RANGE[1]})"
        )
    if r.h1_count == 0:
        issues.append("No <h1>")
    elif r.h1_count > 1:
        issues.append(f"{r.h1_count} <h1> tags")
    if r.canonical and normalise(r.canonical) != normalise(r.url):
        issues.append(f"Canonical points elsewhere: {r.canonical}")
    if r.noindex:
        issues.append("noindex")
    if r.images_without_alt:
        issues.append(f"{r.images_without_alt} image(s) without alt text")
    return issues
