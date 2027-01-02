"""Command-line entry points."""

from __future__ import annotations

import asyncio
import csv
import json
import sys
from datetime import date
from pathlib import Path
from typing import Annotated

import typer

from . import crawler, redirects, report, search_console
from .pages import SEVERITIES

app = typer.Typer(help="Technical SEO checks.", no_args_is_help=True)


def _stop(reason: object) -> typer.Exit:
    typer.echo(f"Error: {reason}", err=True)
    return typer.Exit(2)


@app.command()
def crawl(
    url: str,
    max_pages: Annotated[int, typer.Option(min=1, max=10_000)] = 200,
    concurrency: Annotated[int, typer.Option(min=1, max=20)] = 5,
    json_out: Annotated[Path | None, typer.Option("--json", help="Write the full report as JSON.")] = None,
    html_out: Annotated[
        Path | None, typer.Option("--html", help="Write a self-contained HTML report to share.")
    ] = None,
    redirect_map: Annotated[
        Path | None,
        typer.Option(
            exists=True, dir_okay=False, help="Also check a migration's redirect map (CSV) in the report."
        ),
    ] = None,
    fail_on: Annotated[
        str, typer.Option(help="Exit with 1 on findings of this severity or worse: error, warning or notice.")
    ] = "warning",
) -> None:
    """Crawl a site and report what hurts its search ranking, worst first, with a health score."""
    if fail_on not in SEVERITIES:
        raise typer.BadParameter("use error, warning or notice", param_hint="--fail-on")
    # Anything that stops the audit ends with 2, so a pipeline can't take "couldn't look" for "all good".
    try:
        rows = redirects.load_map(redirect_map) if redirect_map else None
        result = asyncio.run(crawler.crawl(url, max_pages, concurrency))
    except (crawler.CrawlError, redirects.MapError) as e:
        raise _stop(e) from e
    checks = asyncio.run(redirects.check_map(rows)) if rows else None
    counts = result.counts()
    with_issues = [p for p in result.pages if p.findings]
    typer.echo(f"Crawled {len(result.pages)} pages of {result.start_url}, {len(with_issues)} with issues.")
    if result.limit_reached:
        typer.echo(f"Stopped at {max_pages} pages; the site has more. Raise --max-pages to read them.")
    typer.echo(
        f"Health score {result.score}/100: {counts['error']} errors, {counts['warning']} warnings, "
        f"{counts['notice']} notices."
    )
    rank = {s: i for i, s in enumerate(SEVERITIES)}
    for p in sorted(with_issues, key=lambda p: (p.score, p.url)):
        typer.echo(f"\n{p.url}  (score {p.score})")
        for f in sorted(p.findings, key=lambda f: rank[f.severity]):
            typer.echo(f"  - {f.severity:<7} {f.message}")
    if result.broken_links:
        typer.echo("\nBroken links:")
        for src, dst, status in result.broken_links:
            typer.echo(f"  {src} -> {dst} ({status or 'no response'})")
    for title, urls in result.duplicate_titles.items():
        typer.echo(f"\nDuplicate title '{title}' on {len(urls)} pages")
    if result.sitemap_url:
        typer.echo(f"\nSitemap {result.sitemap_url}: {len(result.sitemap_urls)} URLs")
    if checks is not None:
        failed = [r for r in checks if not r.ok]
        typer.echo(f"\nRedirect map: {len(checks) - len(failed)} correct, {len(failed)} with problems.")
    if json_out:
        json_out.write_text(json.dumps(report.to_dict(result, checks), indent=2), encoding="utf-8")
    if html_out:
        html_out.write_text(report.render_html(result, checks), encoding="utf-8")
        typer.echo(f"\nHTML report: {html_out}")
    worst = rank[fail_on]
    failing = any(rank[f.severity] <= worst for p in result.pages for f in p.findings)
    raise typer.Exit(1 if failing or (checks and any(not r.ok for r in checks)) else 0)


@app.command("redirects")
def check_redirects(
    map_file: Annotated[Path, typer.Argument(exists=True, dir_okay=False, help="CSV of from,to URLs")],
    csv_out: Annotated[Path | None, typer.Option("--csv", help="Write every result as CSV.")] = None,
) -> None:
    """Check a migration's redirect map: one 301 hop to the right page, which answers 200."""
    try:
        rows = redirects.load_map(map_file)
    except redirects.MapError as e:
        raise _stop(e) from e
    results = asyncio.run(redirects.check_map(rows))
    failed = [r for r in results if not r.ok]
    correct = len(results) - len(failed)
    typer.echo(f"Checked {len(results)} redirects: {correct} correct, {len(failed)} with problems.")
    for r in failed:
        typer.echo(f"\n{r.source}")
        for problem in r.problems:
            typer.echo(f"  - {problem}")
    if csv_out:
        with csv_out.open("w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(["from", "expected", "final", "hops", "ok", "problems"])
            for r in results:
                w.writerow(
                    [r.source, r.expected, r.chain[-1][0], len(r.chain) - 1, r.ok, "; ".join(r.problems)]
                )
    raise typer.Exit(1 if failed else 0)


def _period(value: str, option: str) -> tuple[date, date]:
    try:
        start, end = (date.fromisoformat(d) for d in value.split(":"))
    except ValueError as e:
        raise typer.BadParameter("use START:END, such as 2026-10-01:2026-10-28", param_hint=option) from e
    if end < start:
        raise typer.BadParameter("ends before it starts", param_hint=option)
    return start, end


@app.command()
def gsc(
    site: Annotated[
        str, typer.Argument(help="Property, e.g. sc-domain:example.com or https://www.example.com/")
    ],
    before: Annotated[str, typer.Option(help="First period, START:END (YYYY-MM-DD)")],
    after: Annotated[str, typer.Option(help="Second period, START:END")],
    credentials: Annotated[Path, typer.Option(exists=True, envvar="GOOGLE_APPLICATION_CREDENTIALS")],
    dimension: Annotated[str, typer.Option(help="page or query")] = "page",
    top: int = 20,
) -> None:
    """Compare Search Console clicks between two periods, biggest losses first."""
    if dimension not in ("page", "query"):
        raise typer.BadParameter("use page or query", param_hint="--dimension")
    b0, b1 = _period(before, "--before")
    a0, a1 = _period(after, "--after")
    if b1 - b0 != a1 - a0:
        days = (b1 - b0).days + 1, (a1 - a0).days + 1
        raise typer.BadParameter(f"compare periods of the same length, not {days[0]} and {days[1]} days")
    api = search_console.GoogleSearchAnalytics(str(credentials))
    changes = search_console.compare(
        search_console.fetch(api, site, b0, b1, dimension), search_console.fetch(api, site, a0, a1, dimension)
    )
    w = csv.writer(sys.stdout)
    w.writerow([dimension, "clicks_before", "clicks_after", "change", "position_before", "position_after"])
    for c in changes[:top]:
        w.writerow(
            [c.key, c.clicks_before, c.clicks_after, c.click_change, c.position_before, c.position_after]
        )


if __name__ == "__main__":
    app()
