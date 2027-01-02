import pytest

from seo_audit.robots import Robots

AGENT = "seo-audit-cli/1.0 (+https://example.com)"


# The examples in RFC 9309 and in Google's description of how it reads robots.txt.
@pytest.mark.parametrize(
    ("rules", "path", "allowed"),
    [
        ("Disallow: /*?sort=", "/shop?sort=price", False),
        ("Disallow: /*?sort=", "/shop", True),
        ("Disallow: /*.pdf$", "/files/a.pdf", False),
        ("Disallow: /*.pdf$", "/files/a.pdf?x=1", True),
        ("Disallow: /shop\nAllow: /shop/public", "/shop/public/1", True),
        ("Allow: /shop/public\nDisallow: /shop", "/shop/private", False),
        ("Allow: /page\nDisallow: /*.htm", "/page.htm", False),
        ("Allow: /folder\nDisallow: /folder", "/folder/page", True),
        ("Allow: /$\nDisallow: /", "/", True),
        ("Allow: /$\nDisallow: /", "/page.htm", False),
        ("Disallow:", "/anything", True),
        ("Disallow: /caf%C3%A9", "/café", False),
        ("Disallow: /a*b*c$", "/a1b2b3c", False),
        ("Disallow: /a*b*c$", "/a1b2b3cd", True),
    ],
)
def test_longest_rule_wins_and_wildcards_work(rules: str, path: str, allowed: bool):
    assert Robots(f"User-agent: *\n{rules}").allows(AGENT, f"https://a.example{path}") is allowed


def test_a_group_that_names_the_crawler_replaces_the_general_one():
    robots = Robots(
        """User-agent: *
Disallow: /  # everyone else
Crawl-delay: 1

User-agent: Googlebot
User-agent: SEO-audit-CLI
Disallow: /private
Crawl-delay: 120
Sitemap: https://a.example/map.xml"""
    )
    assert robots.allows(AGENT, "https://a.example/") and not robots.allows(
        AGENT, "https://a.example/private/x"
    )
    assert not robots.allows("otherbot/1", "https://a.example/")
    assert robots.delay(AGENT) == 10.0  # at most ten seconds
    assert robots.sitemaps == ["https://a.example/map.xml"]
