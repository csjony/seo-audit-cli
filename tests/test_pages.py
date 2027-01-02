from seo_audit.pages import analyse, normalise

DESCRIPTION = "Compact rakes, trowels and pruners chosen for balconies and small gardens, with sizes."
BODY_TEXT = "Small gardens need tools that fold away and still do the job well. " * 12
GOOD = f"""<html lang="en"><head><title>Garden tools for small spaces</title>
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="description" content="{DESCRIPTION}">
<meta property="og:title" content="Garden tools"><meta property="og:image" content="/og.jpg">
<link rel="canonical" href="/tools/"></head>
<body><h1>Garden tools</h1><p>{BODY_TEXT}</p><img src="a.jpg" alt="A trowel">
<a href="/tools/rakes#top">Rakes</a> <a href="https://other.example/x">Elsewhere</a>
<a href="mailto:hi@example.com">Mail</a></body></html>"""


def test_a_clean_page_has_no_issues_and_links_are_normalised():
    r = analyse("https://shop.example/tools/", 200, GOOD)
    assert r.issues == []
    assert r.score == 100
    assert r.word_count > 120
    assert r.canonical == "https://shop.example/tools/"
    assert r.links == ["https://shop.example/tools/rakes", "https://other.example/x"]


def test_finds_common_problems():
    html = """<html><head><title>Hi</title><meta name="robots" content="noindex,follow">
    <link rel="canonical" href="https://shop.example/other/"></head>
    <body><h1>A</h1><h1>B</h1><img src="x.png"><img src="y.png" alt=" ">
    <img src="line.png" alt=""></body></html>"""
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


def test_noindex_is_read_however_it_is_written():
    def noindex(head: str = "", header: str = "") -> bool:
        return analyse("https://a.example/", 200, f"<head>{head}</head>", {"x-robots-tag": header}).noindex

    assert noindex('<META NAME="ROBOTS" CONTENT="NOINDEX, FOLLOW">')
    assert noindex('<meta name="googlebot" content="none">')
    assert noindex(header="googlebot: noindex")
    assert not noindex('<meta name="robots" content="index,follow,max-image-preview:large">')
    assert not noindex(header="otherbot: noindex")


def test_odd_markup_is_read_right():
    html = """<html><head><title>Real title</title></head><body><svg><title>Icon</title></svg>
    <a href="https://[broken">x</a> <a href="whatsapp://send">x</a> <a href="HTTPS://A.example:443/b">x</a>
    庭の道具を長く使うために、毎年冬に刃を研いで油を塗りましょう。</body></html>"""
    r = analyse("https://a.example/", 200, html)
    assert r.title == "Real title"
    assert r.links == ["https://a.example/b"]
    assert 10 <= r.word_count <= 25  # Japanese has no spaces to count words by
    icon_only = analyse("https://a.example/", 200, "<body><svg><title>Icon</title></svg></body>")
    assert icon_only.title is None


def test_normalise():
    assert normalise("https://a.example") == "https://a.example/"
    assert normalise("https://a.example/p#frag") == "https://a.example/p"


def test_reads_structured_data_hreflang_and_scores_by_severity():
    html = """<html><head><title>Rakes and leaf grabbers</title>
    <link rel="alternate" hreflang="de" href="/de/rakes">
    <script type="application/ld+json">{"@context": "https://schema.org", "@graph": [
      {"@type": "Product"}, {"@type": ["BreadcrumbList", "Thing"]}]}</script>
    <script type="application/ld+json">{"@type": "Offer",}</script>
    </head><body><h1>Rakes</h1>
    <script>var words = "these are not counted";</script>Three words here</body></html>"""
    r = analyse("https://shop.example/rakes", 200, html, response_ms=1250)
    assert r.structured_data == ["Product", "BreadcrumbList", "Thing"]
    assert r.structured_data_errors == 1
    assert r.hreflang == {"de": "https://shop.example/de/rakes"}
    assert r.word_count == 4  # "Rakes" plus the text, never the script
    codes = {f.code: f.severity for f in r.findings}
    assert codes["structured_data_invalid"] == "error"
    assert codes["slow"] == "warning"
    assert codes["viewport_missing"] == "warning"
    assert codes["lang_missing"] == "notice"
    assert codes["thin_content"] == "notice"
    errors = sum(f.severity == "error" for f in r.findings)
    warnings = sum(f.severity == "warning" for f in r.findings)
    notices = sum(f.severity == "notice" for f in r.findings)
    assert r.score == 100 - 20 * errors - 7 * warnings - 2 * notices
