"""The crawl report as JSON, and as one self-contained HTML file to share with a client or a team."""

from __future__ import annotations

import json
from dataclasses import asdict
from datetime import UTC, datetime
from importlib.resources import files
from typing import Any

from .crawler import CrawlResult
from .pages import PageReport
from .redirects import RedirectCheck

# What each finding means and what to do about it, shown in the HTML report.
ADVICE: dict[str, tuple[str, str]] = {
    "http_error": ("Page answers with an error", "Fix the page or redirect it, and update links to it."),
    "broken_link": ("Links to a broken page", "Point the link at a working page or remove it."),
    "title_missing": ("Missing title", "Give every page a unique title of 15 to 60 characters."),
    "structured_data_invalid": (
        "Structured data that doesn't parse",
        "Fix the JSON-LD so search engines can read it.",
    ),
    "title_length": ("Title too short or too long", "Keep titles between 15 and 60 characters."),
    "description_missing": ("Missing meta description", "Write a 50 to 160 character summary of the page."),
    "h1_missing": ("No main heading", "Add one <h1> that says what the page is about."),
    "canonical_elsewhere": ("Canonical points to another page", "Check this page shouldn't rank on its own."),
    "noindex": ("Kept out of search results", "Remove noindex if the page should be found."),
    "image_alt": ("Images without alt text", "Describe each image for screen readers and image search."),
    "viewport_missing": ("Not set up for phones", 'Add <meta name="viewport" content="width=device-width">.'),
    "slow": ("Slow to respond", "Cache the page or speed up the server; aim for under 800 ms."),
    "links_to_redirect": ("Links through a redirect", "Link straight to the final URL to save a hop."),
    "orphan": (
        "No internal links to it",
        "Link to the page from related pages, or drop it from the sitemap.",
    ),
    "sitemap_not_indexable": (
        "Sitemap lists a page that can't rank",
        "List only indexable pages in the sitemap.",
    ),
    "hreflang_no_return": (
        "Language versions don't link back",
        "Each language version must list the others.",
    ),
    "duplicate_title": ("Same title as other pages", "Make each title describe its own page."),
    "description_length": (
        "Description too short or too long",
        "Keep descriptions between 50 and 160 characters.",
    ),
    "h1_multiple": ("Several main headings", "Keep one <h1>; use <h2> for sections."),
    "lang_missing": ("No page language", 'Add lang to <html>, for example lang="en".'),
    "thin_content": (
        "Little text",
        "Pages with very little text rarely rank; add useful content or merge them.",
    ),
    "open_graph_missing": ("No link preview", "Add og:title and og:image so shared links show a card."),
    "deep": ("Many clicks from the start page", "Link to it from higher up, such as a category page."),
    "not_in_sitemap": ("Missing from the sitemap", "Add the page to the sitemap so it's found sooner."),
    "duplicate_description": ("Same description as other pages", "Write a description for each page."),
    "heavy": ("Large HTML", "Trim inline scripts and markup."),
}

# The four gauges at the top of the report: which findings count towards each.
AREAS: dict[str, tuple[str, frozenset[str]]] = {
    "Can be found": (
        "Reachable, indexable and in the sitemap",
        frozenset(
            {"http_error", "noindex", "canonical_elsewhere", "orphan", "sitemap_not_indexable"}
            | {"not_in_sitemap", "hreflang_no_return", "deep"}
        ),
    ),
    "Titles and text": (
        "What people read in the results and on the page",
        frozenset(
            {"title_missing", "title_length", "duplicate_title", "description_missing", "description_length"}
            | {
                "duplicate_description",
                "h1_missing",
                "h1_multiple",
                "thin_content",
                "image_alt",
                "lang_missing",
            }
        ),
    ),
    "Links": ("Links that work, straight to the page", frozenset({"broken_link", "links_to_redirect"})),
    "Speed and display": (
        "Quick, ready for phones, and shown well when shared",
        frozenset({"slow", "heavy", "viewport_missing", "open_graph_missing", "structured_data_invalid"}),
    ),
}


def area_scores(pages: list[PageReport]) -> list[dict[str, Any]]:
    """For each area, the share of pages with no error or warning in it, as a percentage."""
    areas = []
    for name, (about, codes) in AREAS.items():
        clean = sum(
            1 for p in pages if not any(f.code in codes and f.severity != "notice" for f in p.findings)
        )
        areas.append({"name": name, "about": about, "score": 100 * clean // len(pages) if pages else 100})
    return areas


def to_dict(result: CrawlResult, redirect_checks: list[RedirectCheck] | None = None) -> dict[str, Any]:
    data = asdict(result)
    for page, raw in zip(result.pages, data["pages"], strict=True):
        raw["score"] = page.score
        raw["indexable"] = page.indexable
    data["score"] = result.score
    data["counts"] = result.counts()
    data["areas"] = area_scores(result.pages)
    data["generated"] = datetime.now(UTC).isoformat(timespec="seconds")
    data["advice"] = {code: {"title": t, "fix": fix} for code, (t, fix) in ADVICE.items()}
    if redirect_checks is not None:
        data["redirect_checks"] = [
            {"source": r.source, "expected": r.expected, "chain": r.chain, "problems": r.problems, "ok": r.ok}
            for r in redirect_checks
        ]
    return data


def render_html(result: CrawlResult, redirect_checks: list[RedirectCheck] | None = None) -> str:
    template = files("seo_audit").joinpath("report.html").read_text(encoding="utf-8")
    # No "<" at all inside the <script> that holds the data: "</script>" would end it, and "<!--<script>"
    # would stop it from ending.
    payload = json.dumps(to_dict(result, redirect_checks)).replace("<", "\\u003c")
    return template.replace("/*DATA*/null", payload)
