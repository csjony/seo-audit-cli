# seo-audit-cli

Technical SEO audits from the command line, in Python:

- **`seo-audit crawl`** crawls a site and its sitemap, finds what hurts its search ranking, scores every page and the whole site out of 100, and writes a **self-contained HTML report** to share with a client or a team (plus JSON for other tools).
- **`seo-audit redirects`** checks a site migration's redirect map: every old URL should **301** straight to its new URL, which should answer 200. `crawl --redirect-map` puts the same check in the report.
- **`seo-audit gsc`** pulls **Google Search Console** performance data for two periods and lists the pages or queries that lost the most clicks, for example before and after a migration.

> Portfolio project, built with AI-assisted engineering.

**[See a real audit](https://csjony.github.io/seo-audit-cli/)**: CI starts a made-up garden tool shop's website with the problems real sites have (`demo/server.py`), runs the tool against it with a redirect map, and publishes the HTML report and the terminal output as they came out. CI also opens the report in a browser to check that it works.

## What it checks

Each finding is an **error**, a **warning** or a **notice**, and takes 20, 7 or 2 points off its page's score; the site's score is the average.

**On each page**

- HTTP errors; missing or out-of-range titles and meta descriptions
- no `<h1>` or several; images without alt text
- a canonical that points elsewhere, and `noindex` in the page or the `X-Robots-Tag` header
- JSON-LD structured data that doesn't parse (and the schema.org types found)
- no viewport tag for phones, no `lang`, thin text, no Open Graph title and image
- slow responses and heavy HTML

**Across the site** (same host, follows `robots.txt`, a page limit and a few requests at a time)

- links to pages that answer 4xx/5xx or not at all, and links that go through a redirect
- titles and descriptions shared by several pages
- the sitemap (from `robots.txt` or `/sitemap.xml`, sitemap indexes too): orphan pages only it knows, entries that can't rank, indexable pages missing from it
- click depth from the start page, and how many pages link to each page
- `hreflang` language versions that don't link back

**301 migration check**, following every hop by hand: temporary redirects (302/307), chains, loops, the wrong destination, a destination that answers 404, and old URLs that don't redirect at all.

Both commands exit with 1 when they find a problem, so they can gate a deploy pipeline; `--fail-on error|warning|notice` sets how strict the crawl is (warnings by default).

**Search Console comparison** uses the Search Analytics API through a service account, pages through results past the API's 25,000-row limit, and sorts by the change in clicks, with average position before and after.

## Use it

```bash
pip install git+https://github.com/csjony/seo-audit-cli
seo-audit crawl https://www.example.com --max-pages 500 --html report.html --json report.json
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
src/seo_audit/report.py          JSON and HTML reports (report.html is the template)
src/seo_audit/redirects.py       redirect map checks
src/seo_audit/search_console.py  Search Analytics API and period comparison
src/seo_audit/cli.py             the commands
```
