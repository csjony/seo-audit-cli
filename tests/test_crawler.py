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
