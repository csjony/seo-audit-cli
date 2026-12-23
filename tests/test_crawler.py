import asyncio

import httpx
import respx

from seo_audit.crawler import crawl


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
