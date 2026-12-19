from seo_audit.pages import analyse, normalise

DESCRIPTION = "Compact rakes, trowels and pruners chosen for balconies and small gardens, with sizes."
GOOD = f"""<html><head><title>Garden tools for small spaces</title>
<meta name="description" content="{DESCRIPTION}">
<link rel="canonical" href="/tools/"></head>
<body><h1>Garden tools</h1><img src="a.jpg" alt="A trowel">
<a href="/tools/rakes#top">Rakes</a> <a href="https://other.example/x">Elsewhere</a>
<a href="mailto:hi@example.com">Mail</a></body></html>"""


def test_a_clean_page_has_no_issues_and_links_are_normalised():
    r = analyse("https://shop.example/tools/", 200, GOOD)
    assert r.issues == []
    assert r.canonical == "https://shop.example/tools/"
    assert r.links == ["https://shop.example/tools/rakes", "https://other.example/x"]


def test_finds_common_problems():
    html = """<html><head><title>Hi</title><meta name="robots" content="noindex,follow">
    <link rel="canonical" href="https://shop.example/other/"></head>
    <body><h1>A</h1><h1>B</h1><img src="x.png"><img src="y.png" alt=" "></body></html>"""
    issues = analyse("https://shop.example/page", 200, html).issues
    assert "Title is 2 characters (aim for 15-60)" in issues
    assert "Missing meta description" in issues
    assert "2 <h1> tags" in issues
    assert "Canonical points elsewhere: https://shop.example/other/" in issues
    assert "noindex" in issues
    assert "2 image(s) without alt text" in issues


def test_noindex_in_the_header_counts():
    r = analyse("https://a.example/", 200, "<title>x</title>", {"X-Robots-Tag": "noindex"})
    assert r.noindex


def test_error_pages_report_only_the_status():
    assert analyse("https://a.example/gone", 404, "").issues == ["HTTP 404"]


def test_normalise():
    assert normalise("https://a.example") == "https://a.example/"
    assert normalise("https://a.example/p#frag") == "https://a.example/p"
