"""A made-up garden tool shop's website with the problems real sites have, for the demo report.

Run: python demo/server.py 8099
"""

import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ORIGIN = "http://127.0.0.1:8099"
DESC = "Garden tools that last, made and sharpened in Leeds, with free repairs for the first two years."
NAV = (
    '<nav><a href="/">Home</a> <a href="/tools/">Tools</a> <a href="/care/sharpening">Care</a> '
    '<a href="/blog/">Blog</a> <a href="/pricing">Pricing</a> <a href="/about">About</a> '
    '<a href="/contact">Contact</a> <a href="/cart/">Basket</a></nav>'
)
FOOT = '<footer><a href="/team">Our team</a></footer>'


def text(topic: str) -> str:
    """About 150 words of plausible copy, so pages aren't flagged as thin unless they should be."""
    return (
        f"<p>{topic} Every Fernway tool starts as a forged steel blank in our Leeds workshop, where it is "
        "ground, heat-treated and fitted to an ash or beech handle that has been seasoned for a year. We "
        "test each one on our own allotments before it goes on sale, and we keep spare parts for every "
        "model we have ever made, so a tool bought today can still be repaired in twenty years.</p>"
        "<p>Our customers are home gardeners, allotment holders and a growing number of professional "
        "landscapers who are tired of replacing cheap tools every season. If something breaks, send it "
        "back: the first two years of repairs are free, and after that we charge only for parts. Orders "
        "placed before two in the afternoon leave the same day, and delivery is free on orders over sixty "
        "pounds anywhere in the United Kingdom.</p>"
    )


def page(
    title: str | None,
    body: str,
    *,
    description: str | None = "",
    lang: str | None = "en",
    viewport: bool = True,
    og: bool = True,
    head: str = "",
) -> str:
    parts = [f"<title>{title}</title>" if title else ""]
    if description == "" and title:
        # A description of its own for each page, unless the page passes one (or None).
        description = (
            f"{title.split(' |')[0]}: forged in Leeds, sharpened by hand and repaired free for two years."
        )
    if description:
        parts.append(f'<meta name="description" content="{description}">')
    if viewport:
        parts.append('<meta name="viewport" content="width=device-width, initial-scale=1">')
    if og and title:
        parts.append(
            f'<meta property="og:title" content="{title}"><meta property="og:image" content="/og.jpg">'
        )
    lang_attr = f' lang="{lang}"' if lang else ""
    return f"<!doctype html><html{lang_attr}><head>{''.join(parts)}{head}</head><body>{NAV}{body}{FOOT}</body></html>"


def product(name: str, valid: bool = True) -> str:
    data = f'{{"@context": "https://schema.org", "@type": "Product", "name": "{name}", "brand": "Fernway"}}'
    if not valid:
        data = data.replace('"brand"', '"brand":,')  # a stray comma breaks the whole block
    return f'<script type="application/ld+json">{data}</script>'


PAGES = {
    "/": page(
        "Fernway Garden Tools",
        "<h1>Garden tools that last</h1>"
        + text("Welcome to Fernway.")
        + '<a href="/tools/rakes">Rakes</a> <a href="/catalogue-2026.pdf">Catalogue</a> <a href="/de/">Deutsch</a>',
        description=DESC,
        head='<link rel="alternate" hreflang="de" href="/de/"><link rel="alternate" hreflang="en" href="/">',
    ),
    "/de/": page(
        "Fernway Gartenwerkzeuge",
        "<h1>Gartenwerkzeug, das hält</h1>" + text("Willkommen bei Fernway."),
        lang="de",
        description="Gartenwerkzeug, das hält: in Leeds geschmiedet und geschliffen, mit zwei Jahren freier Reparatur.",
    ),
    "/tools/": page(
        "All tools | Fernway Garden Tools",
        "<h1>All tools</h1>"
        + text("Choose a tool.")
        + '<a href="/tools/rakes">Rakes</a> <a href="/tools/pruners">Pruners</a> '
        '<a href="/tools/trowels">Trowels</a> <a href="/tools/shears">Shears</a>',
    ),
    "/tools/rakes": page(
        "Forged steel rakes | Fernway Garden Tools",
        "<h1>Rakes</h1>"
        + text("Our rakes have twelve forged tines.")
        + '<img src="/rake.jpg" alt="A steel rake">',
        head=product("Forged rake"),
        description="Twelve-tine forged steel rakes with ash handles, made in Leeds and repaired free for two years.",
    ),
    "/tools/pruners": page(
        "Bypass pruners | Fernway Garden Tools",
        "<h1>Pruners</h1>" + text("Bypass pruners for live stems."),
        head=product("Bypass pruner"),
        description="Hand tools for small gardens and allotments.",
    ),
    "/tools/trowels": page(
        "Trowels | Fernway Garden Tools",
        "<h1>Trowels</h1>" + text("Trowels for planting bulbs."),
        description="Hand tools for small gardens and allotments.",
    ),
    "/tools/shears": page(
        "Hedge shears | Fernway Garden Tools",
        "<h1>Hedge shears</h1>" + text("Shears with a wavy edge."),
        head=product("Hedge shears", valid=False),
    ),
    "/care/sharpening": page(
        "How to sharpen garden tools | Fernway",
        "<h1>Sharpening</h1>" + text("A sharp edge cuts cleanly.") + '<img src="/file.jpg">',
    ),
    "/pricing": page(
        "Pricing | Fernway Garden Tools",
        "<h1>Pricing</h1><h1>Plans</h1>" + text("Prices include VAT.") + "<img src='/rake.jpg'>",
        description=None,
    ),
    "/blog/": page(
        "Blog | Fernway Garden Tools",
        "<h1>Blog</h1>"
        + text("News from the workshop.")
        + '<a href="/blog/spring-planting">Spring planting</a> '
        '<a href="/blog/page/2">Older posts</a>',
    ),
    "/blog/page/2": page(
        "Blog, page 2 | Fernway Garden Tools",
        "<h1>Blog, page 2</h1>" + text("Older posts.") + '<a href="/blog/page/3">Older</a>',
    ),
    "/blog/page/3": page(
        "Blog, page 3 | Fernway Garden Tools",
        "<h1>Blog, page 3</h1>"
        + text("Even older posts.")
        + '<a href="/blog/winter-storage">Winter storage</a>',
    ),
    "/blog/winter-storage": page(
        "Storing tools over winter | Fernway Garden Tools",
        "<h1>Winter storage</h1>" + text("Oil the blades."),
    ),
    "/blog/spring-planting": page(
        "Fernway Garden Tools",
        "<h1>Spring planting</h1>"
        + text("March is for broad beans.")
        + '<a href="/blog/old-post">An older post</a> <a href="/old/pricing.html">Our prices</a>',
        head=f'<link rel="canonical" href="{ORIGIN}/blog/spring-planting-guide">',
    ),
    "/about": page(
        "About us | Fernway Garden Tools",
        "<h1>About us</h1>" + text("We started in a garage."),
        head='<meta name="robots" content="noindex">',
    ),
    "/team": page(
        "Meet the whole Fernway Garden Tools team of makers, sharpeners, packers and gardeners in Leeds",
        "<p>Our team</p>" + text("Twelve of us work here."),
        lang=None,
        viewport=False,
        og=False,
    ),
    "/contact": page(
        "Contact us | Fernway Garden Tools", "<h1>Contact</h1><p>Email hello@fernway.example.</p>"
    ),
    "/garden-guide": page(
        "A year in the garden | Fernway Garden Tools",
        "<h1>A year in the garden</h1>" + text("Month by month."),
    ),
}
SLOW = {"/tools/shears": 1.1}

SITEMAP = [
    "/", "/de/", "/tools/", "/tools/rakes", "/tools/pruners", "/tools/shears", "/care/sharpening",
    "/blog/", "/about", "/garden-guide", "/discontinued-hoe",
]  # fmt: skip

# old URL -> (status, new URL)
REDIRECTS = {
    "/old/blog/spring": (301, "/blog/spring-planting"),
    "/old/pricing.html": (302, "/pricing"),
    "/old/about-us": (301, "/old/about-us/"),
    "/old/about-us/": (301, "/about"),
    "/old/team": (301, "/team-page"),
    "/old/loop-a": (301, "/old/loop-b"),
    "/old/loop-b": (301, "/old/loop-a"),
}


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802
        path = self.path.split("?")[0]
        if path == "/robots.txt":
            body = f"User-agent: *\nDisallow: /cart/\nSitemap: {ORIGIN}/sitemap.xml\n"
            return self.send(200, body, "text/plain")
        if path == "/sitemap.xml":
            urls = "".join(f"<url><loc>{ORIGIN}{p}</loc></url>" for p in SITEMAP)
            return self.send(200, f'<?xml version="1.0"?><urlset>{urls}</urlset>', "application/xml")
        if path in REDIRECTS:
            status, to = REDIRECTS[path]
            self.send_response(status)
            self.send_header("Location", to)
            self.end_headers()
            return None
        if path == "/old/contact":
            return self.send(200, page("Contact", "<h1>Contact</h1>"))
        if path in PAGES:
            time.sleep(SLOW.get(path, 0))
            return self.send(200, PAGES[path])
        return self.send(404, page("Page not found | Fernway", "<h1>Not found</h1>"))

    def do_HEAD(self):  # noqa: N802
        self.do_GET()

    def send(self, status, body, kind="text/html; charset=utf-8"):
        data = body.encode()
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)

    def log_message(self, *args):
        pass


if __name__ == "__main__":
    ThreadingHTTPServer(("127.0.0.1", int(sys.argv[1])), Handler).serve_forever()
