import asyncio
import gzip

import httpx
import pytest
import respx

from seo_audit.crawler import CrawlError, CrawlResult, crawl

HTML = {"content-type": "text/html"}


def run(url: str, **options) -> CrawlResult:
    async def go():
        async with httpx.AsyncClient() as client:
            return await asyncio.wait_for(crawl(url, client=client, **options), timeout=20)

    return asyncio.run(go())


def page(title: str, *links: str, h1: str = "Heading") -> str:
    anchors = "".join(f'<a href="{href}">x</a>' for href in links)
    return (
        f"<html><head><title>{title}</title>"
        '<meta name="description" content="A description that is long enough to pass the length check here.">'
        f"</head><body><h1>{h1}</h1>{anchors}</body></html>"
    )


@respx.mock
def test_crawls_the_site_respecting_robots_and_reports_broken_links():
    html = {"content-type": "text/html"}
    respx.get("https://site.example/robots.txt").respond(200, text="User-agent: *\nDisallow: /private/")
    respx.get("https://site.example/sitemap.xml").respond(404)
    respx.get("https://site.example/").respond(
        200,
        headers=html,
        text=page("Home page of the site", "/about", "/missing", "/private/x", "https://elsewhere.example/"),
    )
    respx.get("https://site.example/about").respond(
        200, headers=html, text=page("Home page of the site", "/")
    )
    respx.get("https://site.example/missing").respond(404, headers=html, text="nope")
    private = respx.get("https://site.example/private/x").respond(200, headers=html, text="secret")
    elsewhere = respx.get("https://elsewhere.example/").respond(200)

    async def run():
        async with httpx.AsyncClient() as client:
            return await crawl("https://site.example", client=client)

    result = asyncio.run(run())

    assert [p.url for p in result.pages] == [
        "https://site.example/",
        "https://site.example/about",
        "https://site.example/missing",
    ]
    assert result.broken_links == [("https://site.example/", "https://site.example/missing", 404)]
    assert result.blocked_by_robots == ["https://site.example/private/x"]
    assert result.duplicate_titles == {
        "Home page of the site": ["https://site.example/", "https://site.example/about"]
    }
    assert not private.called and not elsewhere.called  # robots.txt and other hosts are respected


@respx.mock
def test_max_pages_limits_the_crawl():
    html = {"content-type": "text/html"}
    respx.get("https://big.example/robots.txt").respond(404)
    respx.get("https://big.example/sitemap.xml").respond(404)
    respx.get(url__regex=r"https://big\.example/p\d+").mock(
        side_effect=lambda req: httpx.Response(
            200,
            headers=html,
            text=page(f"Page {req.url.path} title here", f"{req.url.path}0", f"{req.url.path}1"),
        )
    )
    respx.get("https://big.example/").respond(
        200, headers=html, text=page("Start page title here", "/p1", "/p2")
    )

    async def run():
        async with httpx.AsyncClient() as client:
            return await crawl("https://big.example/", max_pages=5, client=client)

    assert len(asyncio.run(run()).pages) == 5


@respx.mock
def test_site_findings_sitemap_orphans_redirects_and_hreflang():
    html = {"content-type": "text/html"}
    respx.get("https://shop.example/robots.txt").respond(
        200, text="User-agent: *\nAllow: /\nSitemap: https://shop.example/sitemaps/index.xml"
    )
    respx.get("https://shop.example/sitemaps/index.xml").respond(
        200,
        text="<sitemapindex><sitemap><loc>https://shop.example/sitemaps/pages.xml</loc></sitemap></sitemapindex>",
    )
    respx.get("https://shop.example/sitemaps/pages.xml").respond(
        200,
        text="<urlset><url><loc>https://shop.example/</loc></url>"
        "<url><loc>https://shop.example/hidden</loc></url>"
        "<url><loc>https://shop.example/gone</loc></url></urlset>",
    )
    respx.get("https://shop.example/").respond(
        200,
        headers=html,
        text=page("Home page of the shop", "/old-rakes", "/de/", h1="Home").replace(
            "<head>", '<head><link rel="alternate" hreflang="de" href="/de/">'
        ),
    )
    respx.get("https://shop.example/old-rakes").respond(301, headers={"location": "/rakes"})
    respx.get("https://shop.example/rakes").respond(200, headers=html, text=page("Rakes for every garden"))
    respx.get("https://shop.example/de/").respond(200, headers=html, text=page("Startseite des Ladens"))
    respx.get("https://shop.example/hidden").respond(200, headers=html, text=page("A page nobody links to"))
    respx.get("https://shop.example/gone").respond(404, headers=html, text="gone")

    async def run():
        async with httpx.AsyncClient(follow_redirects=True) as client:
            return await crawl("https://shop.example/", client=client)

    result = asyncio.run(run())
    pages = {p.url: p for p in result.pages}
    codes = {url: {f.code for f in p.findings} for url, p in pages.items()}

    assert result.sitemap_url == "https://shop.example/sitemaps/index.xml"
    assert result.sitemap_urls == [
        "https://shop.example/",
        "https://shop.example/hidden",
        "https://shop.example/gone",
    ]
    assert result.redirects == {"https://shop.example/old-rakes": "https://shop.example/rakes"}
    assert "links_to_redirect" in codes["https://shop.example/"]
    assert "hreflang_no_return" in codes["https://shop.example/"]  # /de/ doesn't link back
    assert "orphan" in codes["https://shop.example/hidden"]
    assert "not_in_sitemap" in codes["https://shop.example/rakes"]
    assert codes["https://shop.example/gone"] == {"http_error"}
    assert pages["https://shop.example/rakes"].depth == 1
    assert pages["https://shop.example/rakes"].inlinks == 1
    assert pages["https://shop.example/hidden"].depth is None
    assert 0 < result.score < 100
    assert result.counts()["error"] >= 1


@respx.mock
def test_follows_the_start_page_to_its_real_host():
    respx.get("https://site.example/").respond(301, headers={"location": "https://www.site.example/"})
    respx.get("https://www.site.example/robots.txt").respond(404)
    respx.get("https://www.site.example/sitemap.xml").respond(404)
    respx.get("https://www.site.example/").respond(200, headers=HTML, text=page("Home page here", "/a"))
    respx.get("https://www.site.example/a").respond(200, headers=HTML, text=page("Another page here"))
    result = run("site.example")
    assert result.start_url == "https://www.site.example/"
    assert len(result.pages) == 2


@respx.mock
@pytest.mark.parametrize(
    ("robots", "start", "why"),
    [
        (httpx.Response(404), httpx.ConnectTimeout("slow"), "gave no answer"),
        (httpx.Response(503, headers={"retry-after": "0"}), httpx.Response(200, headers=HTML), "answers 503"),
        (httpx.Response(200, text="User-agent: *\nDisallow: /"), httpx.Response(200, headers=HTML), "allow"),
        (
            httpx.Response(404),
            httpx.Response(200, headers={"content-type": "image/png"}),
            "isn't an HTML page",
        ),
        (httpx.Response(404), httpx.Response(302, headers={"location": "/"}), "in a loop"),
    ],
)
def test_a_site_it_cannot_read_gets_no_score(robots, start, why):
    respx.get("https://a.example/robots.txt").mock(side_effect=lambda _: robots)
    respx.get("https://a.example/sitemap.xml").respond(404)
    respx.get("https://a.example/").mock(
        side_effect=start if isinstance(start, Exception) else lambda _: start
    )
    with pytest.raises(CrawlError, match=why):
        run("https://a.example/")


@respx.mock
def test_unusual_links_neither_stop_nor_mislead_the_crawl():
    respx.get("https://a.example/robots.txt").respond(200, text="User-agent: *\nDisallow: /private")
    respx.get("https://a.example/sitemap.xml").respond(404)
    links = ["/loop", "/to-private", "/to-other", "/busy", "/film.mp4", "https://[oops", "/bad-target"]
    respx.get("https://a.example/").respond(200, headers=HTML, text=page("Home page here", *links))
    respx.get("https://a.example/loop").respond(301, headers={"location": "/loop"})
    respx.get("https://a.example/to-private").respond(301, headers={"location": "/private/x"})
    private = respx.get("https://a.example/private/x").respond(200)
    respx.get("https://a.example/to-other").respond(301, headers={"location": "https://b.example/"})
    other = respx.get("https://b.example/").respond(200)
    respx.get("https://a.example/bad-target").respond(301, headers={"location": "https://[oops"})
    busy = respx.get("https://a.example/busy")
    busy.side_effect = [
        httpx.Response(429, headers={"retry-after": "0"}),
        httpx.Response(200, headers=HTML, text=page("Busy page, second try")),
    ]
    respx.get("https://a.example/film.mp4").respond(200, headers={"content-type": "video/mp4"})

    result = run("https://a.example/")
    assert [p.url for p in result.pages] == ["https://a.example/", "https://a.example/busy"]
    assert result.broken_links == [
        ("https://a.example/", "https://a.example/bad-target", 0),
        ("https://a.example/", "https://a.example/loop", 0),
    ]
    assert not private.called and not other.called
    assert result.redirects["https://a.example/to-other"] == "https://b.example/"


@respx.mock
def test_reads_every_sitemap_zipped_or_not_and_their_escaped_addresses():
    respx.get("https://a.example/robots.txt").respond(
        200, text="Sitemap: https://a.example/index.php\nSitemap: https://a.example/more.xml.gz"
    )
    respx.get("https://a.example/index.php").respond(
        200,
        text="<sitemapindex><sitemap><loc>https://a.example/map.php?n=1&amp;v=2</loc></sitemap></sitemapindex>",
    )
    respx.get("https://a.example/map.php?n=1&v=2").respond(
        200, text="<urlset><url><loc><![CDATA[https://a.example/]]></loc></url></urlset>"
    )
    zipped = gzip.compress(b"<urlset><url><loc>https://a.example/p?a=1&amp;b=2</loc></url></urlset>")
    respx.get("https://a.example/more.xml.gz").respond(200, content=zipped)
    respx.get("https://a.example/").respond(200, headers=HTML, text=page("Home page here"))
    respx.get("https://a.example/p?a=1&b=2").respond(200, headers=HTML, text=page("Only in the sitemap"))
    result = run("https://a.example/")
    assert set(result.sitemap_urls) == {"https://a.example/", "https://a.example/p?a=1&b=2"}
    assert len(result.pages) == 2


@respx.mock
def test_linked_pages_come_before_sitemap_ones_when_the_limit_is_short():
    respx.get("https://a.example/robots.txt").respond(404)
    locs = "".join(f"<url><loc>https://a.example/s{i}</loc></url>" for i in range(20))
    respx.get("https://a.example/sitemap.xml").respond(200, text=f"<urlset>{locs}</urlset>")
    respx.get("https://a.example/").respond(200, headers=HTML, text=page("Home page here", "/s19", "/s18"))
    respx.get(url__regex=r"https://a\.example/s\d+").respond(
        200, headers=HTML, text=page("A page of the site")
    )
    result = run("https://a.example/", max_pages=3)
    assert [p.url for p in result.pages] == [
        "https://a.example/",
        "https://a.example/s18",
        "https://a.example/s19",
    ]
    assert result.limit_reached
    assert not any(f.code == "orphan" for p in result.pages for f in p.findings)
