"""A tiny made-up website with typical SEO problems, for the demo report.

Run: python demo/server.py 8099
"""

import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


def page(title, body, head=""):
    t = f"<title>{title}</title>" if title else ""
    return f"<!doctype html><html><head>{t}{head}</head><body>{body}</body></html>"


DESC = '<meta name="description" content="Garden tools that last, sold by the people who make them.">'
NAV = (
    '<a href="/pricing">Pricing</a> <a href="/blog/spring-planting">Blog</a> '
    '<a href="/about">About</a> <a href="/team">Team</a>'
)

PAGES = {
    "/": page(
        "Fernway Garden Tools",
        f"<h1>Garden tools that last</h1>{NAV} <a href='/catalogue-2025.pdf'>Catalogue</a>",
        DESC,
    ),
    "/pricing": page(
        "Pricing | Fernway Garden Tools",
        f"<h1>Pricing</h1><h1>Plans</h1>{NAV} <img src='/rake.jpg'>",
    ),
    "/blog/spring-planting": page(
        "Fernway Garden Tools",
        f"<h1>Spring planting</h1>{NAV} <a href='/blog/old-post'>Older post</a>",
        DESC + '<link rel="canonical" href="http://127.0.0.1:8099/blog/spring-planting-guide">',
    ),
    "/about": page(
        "About us | Fernway Garden Tools",
        f"<h1>About us</h1>{NAV}",
        DESC + '<meta name="robots" content="noindex">',
    ),
    "/team": page(
        "Meet the whole Fernway Garden Tools team of makers, sharpeners, packers and gardeners in Leeds",
        f"<p>Our team</p>{NAV}",
        DESC,
    ),
}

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
            return self.send(200, "User-agent: *\nAllow: /\n", "text/plain")
        if path in REDIRECTS:
            status, to = REDIRECTS[path]
            self.send_response(status)
            self.send_header("Location", to)
            self.end_headers()
            return None
        if path == "/old/contact":
            return self.send(200, page("Contact", "<h1>Contact</h1>", DESC))
        if path in PAGES:
            return self.send(200, PAGES[path])
        return self.send(404, page("Not found", "<h1>Not found</h1>"))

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
