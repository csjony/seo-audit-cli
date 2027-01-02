<div align="center">

# SEO audit CLI

**A technical SEO crawler for the command line: a health score, errors and warnings per page, redirect checks for migrations, and a shareable HTML report.**

<p><a href="https://csjony.github.io/seo-audit-cli/"><img alt="See a report" src="https://img.shields.io/badge/See%20a%20report-fresh%20every%20morning-0c3b28?style=for-the-badge"></a></p>

<p><a href="https://github.com/csjony/seo-audit-cli/actions/workflows/ci.yml"><img alt="CI" src="https://github.com/csjony/seo-audit-cli/actions/workflows/ci.yml/badge.svg"></a>
<a href="https://github.com/csjony/seo-audit-cli/actions/workflows/pages.yml"><img alt="Demo site build" src="https://github.com/csjony/seo-audit-cli/actions/workflows/pages.yml/badge.svg"></a><br>
<img alt="Python" src="https://img.shields.io/badge/Python-3776AB?style=flat-square&logo=python&logoColor=white">
<img alt="httpx" src="https://img.shields.io/badge/httpx-1F2937?style=flat-square">
<img alt="pytest" src="https://img.shields.io/badge/pytest-0A9EDC?style=flat-square&logo=pytest&logoColor=white">
<img alt="ruff" src="https://img.shields.io/badge/ruff-D7FF64?style=flat-square">
<img alt="mypy" src="https://img.shields.io/badge/mypy-2A6DB2?style=flat-square">
<img alt="license MIT" src="https://img.shields.io/badge/license%20MIT-64748b?style=flat-square"></p>

</div>

> Portfolio project, built with AI-assisted engineering.

![SEO audit walkthrough: the report with its score, what to fix first, and one page as it looks in search results](docs/walkthrough.gif)

The demo is the report itself: CI crawls a made-up shop with the problems real sites have, every morning and on every push, and publishes what the tool wrote.

## For reviewers

**What it shows, in 30 seconds**

- A crawler that handles the details: `robots.txt` with wildcards, zipped and nested sitemaps, redirects, crawl depth, inlinks, orphan pages and hreflang.
- A findings model with severities and a score, rather than a list of strings.
- Migration checks: a 301 redirect map verified hop by hop.
- Exit codes for CI that don't mistake "couldn't look" for "all good"; typed with mypy, linted with ruff, and tested.

**Code worth reading**

| File | Why |
| --- | --- |
| [`src/seo_audit/crawler.py`](src/seo_audit/crawler.py) | The crawl: sitemaps, redirects, depth, inlinks and site-wide checks |
| [`src/seo_audit/robots.py`](src/seo_audit/robots.py) | `robots.txt` by the standard: wildcards, and the longest rule wins |
| [`src/seo_audit/pages.py`](src/seo_audit/pages.py) | Per-page checks and the scoring |
| [`src/seo_audit/redirects.py`](src/seo_audit/redirects.py) | Judging a redirect chain against the map |
| [`src/seo_audit/report.py`](src/seo_audit/report.py) | The self-contained HTML report |
| [`tests/test_crawler.py`](tests/test_crawler.py) | Crawler tests on a local site |

## What it checks

Each finding is an **error**, a **warning** or a **notice**, and takes 20, 7 or 2 points off its page's score; the site's score is the average.

**On each page**

- HTTP errors; missing or out-of-range titles and meta descriptions
- no `<h1>` or several; images without alt text
- a canonical that points elsewhere, and `noindex` in the page or the `X-Robots-Tag` header
- JSON-LD structured data that doesn't parse (and the schema.org types found)
- no viewport tag for phones, no `lang`, thin text, no Open Graph title and image
- slow responses and heavy HTML

**Across the site** (same host, a page limit and a few requests at a time; follows `robots.txt` with its crawl delay, and waits when the site answers 429 or 503)

- links to pages that answer 4xx/5xx or not at all, and links that go through a redirect
- titles and descriptions shared by several pages
- the sitemaps (from `robots.txt` or `/sitemap.xml`; indexes and `.gz` files too): orphan pages only it knows, entries that can't rank, indexable pages missing from it
- click depth from the start page, and how many pages link to each page
- `hreflang` language versions that don't link back

**301 migration check**, following every hop by hand: temporary redirects (302/307), chains, loops, the wrong destination, a destination that answers 404, and old URLs that don't redirect at all.

Both commands exit with 1 when they find a problem and with 2 when they couldn't check (the site is down, `robots.txt` shuts crawlers out, the map has no redirects), so they can gate a deploy pipeline; `--fail-on error|warning|notice` sets how strict the crawl is (warnings by default).

**Search Console comparison** uses the Search Analytics API through a service account, pages through results past the API's 25,000-row limit, and sorts by the change in clicks, with average position before and after. The two periods must be equally long.

It reads the HTML the server sends and doesn't run scripts, so text and links that only JavaScript adds are missing from the report.

## Use it

```bash
pip install git+https://github.com/csjony/seo-audit-cli
seo-audit crawl www.example.com --max-pages 500 --html report.html --json report.json
seo-audit redirects examples/redirect-map.csv --csv results.csv
```

For Search Console, create a service account in Google Cloud, enable the Search Console API, and add the account's email as a user on the property. Then:

```bash
export GOOGLE_APPLICATION_CREDENTIALS=service-account.json
seo-audit gsc sc-domain:example.com \
  --before 2026-10-01:2026-10-28 --after 2026-11-05:2026-12-02 --dimension page
```

## Develop

```bash
python -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]"
pytest && ruff check . && mypy src
```

Tests mock HTTP with respx and fake the Search Console API, so they run offline.

## Layout

```
src/seo_audit/pages.py           checks for one HTML page, findings and scores
src/seo_audit/crawler.py         polite async crawler, sitemap and site-wide checks
src/seo_audit/web.py             requests, redirects hop by hop, retries and size limits
src/seo_audit/robots.py          robots.txt rules
src/seo_audit/report.py          JSON and HTML reports (report.html is the template)
src/seo_audit/redirects.py       redirect map checks
src/seo_audit/search_console.py  Search Analytics API and period comparison
src/seo_audit/cli.py             the commands
```
