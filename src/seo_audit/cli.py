"""Command-line entry points."""

from __future__ import annotations

import asyncio
import csv
import json
import sys
from dataclasses import asdict
from datetime import date
from pathlib import Path
from typing import Annotated

import typer

from . import crawler, redirects, search_console

app = typer.Typer(help="Technical SEO checks.", no_args_is_help=True)


@app.command()
def crawl(
    url: str,
    max_pages: Annotated[int, typer.Option(min=1, max=10_000)] = 200,
    concurrency: Annotated[int, typer.Option(min=1, max=20)] = 5,
    json_out: Annotated[Path | None, typer.Option("--json", help="Write the full report as JSON.")] = None,
) -> None:
    """Crawl a site and list pages with problems, broken links and duplicate titles."""
    result = asyncio.run(crawler.crawl(url, max_pages, concurrency))
    with_issues = [p for p in result.pages if p.issues]
    typer.echo(f"Crawled {len(result.pages)} pages, {len(with_issues)} with issues.")
    for p in with_issues:
        typer.echo(f"\n{p.url}")
        for issue in p.issues:
            typer.echo(f"  - {issue}")
    if result.broken_links:
        typer.echo("\nBroken links:")
        for src, dst, status in result.broken_links:
            typer.echo(f"  {src} -> {dst} ({status or 'no response'})")
    for title, urls in result.duplicate_titles.items():
        typer.echo(f"\nDuplicate title '{title}' on {len(urls)} pages")
    if json_out:
        json_out.write_text(json.dumps(asdict(result), indent=2), encoding="utf-8")
    raise typer.Exit(1 if with_issues or result.broken_links else 0)


@app.command("redirects")
def check_redirects(
    map_file: Annotated[Path, typer.Argument(exists=True, dir_okay=False, help="CSV of from,to URLs")],
    csv_out: Annotated[Path | None, typer.Option("--csv", help="Write every result as CSV.")] = None,
) -> None:
    """Check a migration's redirect map: one 301 hop to the right page, which answers 200."""
    rows = redirects.load_map(map_file)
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
    api = search_console.GoogleSearchAnalytics(str(credentials))
    b0, b1 = (date.fromisoformat(d) for d in before.split(":"))
    a0, a1 = (date.fromisoformat(d) for d in after.split(":"))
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
