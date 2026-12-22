# seo-audit-cli

Technical SEO checks from the command line, in Python:

- **`seo-audit crawl`** crawls a site and reports pages with problems, broken links and duplicate titles.
- **`seo-audit redirects`** checks a site migration's redirect map: every old URL should **301** straight to its new URL, which should answer 200.
- **`seo-audit gsc`** pulls **Google Search Console** performance data for two periods and lists the pages or queries that lost the most clicks, for example before and after a migration.

> Portfolio project, built with AI-assisted engineering.

**[See a real run](https://csjony.github.io/seo-audit-cli/)**: CI starts a small made-up website with typical problems (`demo/server.py`), runs the crawl and the redirect check against it, and publishes the unedited output.

## What it checks

**Crawl audit** (same host, follows `robots.txt`, a page limit and a few requests at a time):

- missing or out-of-range `<title>` and meta description
- no `<h1>` or several
- a canonical that points to another page, and `noindex` in the page or the `X-Robots-Tag` header
- images without alt text
- links to pages that answer 4xx/5xx or not at all, with the page that links to them
- titles shared by several pages

**301 migration check**, following every hop by hand:

- temporary redirects (302/307) where a permanent 301 keeps rankings
- chains of more than one hop
- loops
- the wrong destination, or a destination that answers 404
- old URLs that don't redirect at all

Both commands exit with 1 when they find a problem, so they can gate a deploy pipeline.

**Search Console comparison** uses the Search Analytics API through a service account, pages through results past the API's 25,000-row limit, and sorts by the change in clicks, with average position before and after.

## Use it

```bash
pip install git+https://github.com/csjony/seo-audit-cli
seo-audit crawl https://www.example.com --max-pages 500 --json report.json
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
src/seo_audit/pages.py           checks for one HTML page
src/seo_audit/crawler.py         polite async crawler
src/seo_audit/redirects.py       redirect map checks
src/seo_audit/search_console.py  Search Analytics API and period comparison
src/seo_audit/cli.py             the commands
```
