from datetime import date

from seo_audit.search_console import Row, compare, fetch


class FakeApi:
    def __init__(self, total: int):
        self.total = total
        self.bodies = []

    def query(self, site_url, body):
        self.bodies.append(body)
        start, limit = body["startRow"], body["rowLimit"]
        n = max(0, min(limit, self.total - start))
        return {
            "rows": [
                {"keys": [f"/p{start + i}"], "clicks": 1, "impressions": 10, "ctr": 0.1, "position": 5.0}
                for i in range(n)
            ]
        }


def test_fetch_pages_through_large_results():
    api = FakeApi(total=30_000)
    rows = fetch(api, "sc-domain:example.com", date(2026, 11, 1), date(2026, 11, 30))
    assert len(rows) == 30_000
    assert [b["startRow"] for b in api.bodies] == [0, 25_000]
    assert api.bodies[0]["dimensions"] == ["page"] and api.bodies[0]["startDate"] == "2026-11-01"


def test_compare_lists_biggest_losses_first_and_skips_tiny_pages():
    before = [Row("/a", 100, 1000, 0.1, 3.0), Row("/b", 50, 500, 0.1, 4.0), Row("/tiny", 2, 20, 0.1, 9.0)]
    after = [Row("/a", 20, 900, 0.02, 9.0), Row("/b", 60, 520, 0.11, 3.5), Row("/new", 30, 300, 0.1, 5.0)]
    changes = compare(before, after)
    assert [c.key for c in changes] == ["/a", "/b", "/new"]
    assert changes[0].click_change == -80 and changes[0].position_after == 9.0
    assert changes[2].clicks_before == 0 and changes[2].position_before is None
