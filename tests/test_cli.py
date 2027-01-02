from pathlib import Path

import httpx
import respx
from typer.testing import CliRunner

from seo_audit.cli import app


@respx.mock
def test_redirects_command_exit_code_and_csv(tmp_path: Path):
    respx.get("https://old.example/a").respond(301, headers={"location": "https://new.example/a"})
    respx.get("https://new.example/a").respond(200)
    respx.get("https://old.example/b").respond(302, headers={"location": "https://new.example/b"})
    respx.get("https://new.example/b").respond(200)
    m = tmp_path / "map.csv"
    m.write_text(
        "from,to\nhttps://old.example/a,https://new.example/a\nhttps://old.example/b,https://new.example/b\n"
    )
    out = tmp_path / "out.csv"

    result = CliRunner().invoke(app, ["redirects", str(m), "--csv", str(out)])

    assert result.exit_code == 1  # one problem, so CI pipelines fail
    assert "1 correct, 1 with problems" in result.output
    assert "Temporary redirect (302)" in result.output
    assert out.read_text().splitlines()[0] == "from,expected,final,hops,ok,problems"


@respx.mock
def test_crawl_writes_json_and_html_reports_and_fail_on(tmp_path: Path):
    import json

    html = {"content-type": "text/html"}
    respx.get("https://tiny.example/robots.txt").respond(404)
    respx.get("https://tiny.example/sitemap.xml").respond(404)
    respx.get("https://tiny.example/").respond(
        200,
        headers=html,
        text="<html><head><title>Tiny <script>alert(1)</script> site</title></head>"
        "<body><h1>Hi</h1></body></html>",
    )
    out_json, out_html = tmp_path / "r.json", tmp_path / "r.html"

    result = CliRunner().invoke(
        app, ["crawl", "https://tiny.example/", "--json", str(out_json), "--html", str(out_html)]
    )

    assert result.exit_code == 1  # warnings fail by default
    assert "Health score" in result.output
    data = json.loads(out_json.read_text())
    assert data["pages"][0]["score"] == data["score"] < 100
    page = out_html.read_text()
    assert '"start_url": "https://tiny.example/"' in page
    assert "alert(1)\\u003c/script>" in page  # page text can't close the script that holds the data

    only_errors = CliRunner().invoke(app, ["crawl", "https://tiny.example/", "--fail-on", "error"])
    assert only_errors.exit_code == 0
    bad = CliRunner().invoke(app, ["crawl", "https://tiny.example/", "--fail-on", "everything"])
    assert bad.exit_code == 2


def test_area_scores_count_pages_without_errors_or_warnings():
    from seo_audit.pages import PageReport
    from seo_audit.report import ADVICE, AREAS, area_scores

    fine, broken = PageReport(url="https://a.example/", status=200), PageReport("https://a.example/b", 200)
    fine.add("links_to_redirect", "notice", "a notice doesn't count")
    broken.add("broken_link", "error", "Links to a broken page")
    scores = {a["name"]: a["score"] for a in area_scores([fine, broken])}
    assert scores == {"Can be found": 100, "Titles and text": 100, "Links": 50, "Speed and display": 100}

    # Every finding the report explains belongs to exactly one area.
    codes = [c for _, group in AREAS.values() for c in group]
    assert sorted(codes) == sorted(ADVICE)


@respx.mock
def test_an_audit_that_could_not_run_is_not_a_pass(tmp_path: Path):
    respx.get("https://down.example/").mock(side_effect=httpx.ConnectError("refused"))
    result = CliRunner().invoke(app, ["crawl", "https://down.example/"])
    assert result.exit_code == 2
    assert "gave no answer" in result.output and "Health score" not in result.output

    empty = tmp_path / "map.csv"
    empty.write_text("from,to\n")
    result = CliRunner().invoke(app, ["redirects", str(empty)])
    assert result.exit_code == 2 and "no redirects in it" in result.output


def test_search_console_periods_are_checked_before_anything_is_asked(tmp_path: Path):
    key = tmp_path / "key.json"
    key.write_text("{}")

    def gsc(before: str, after: str):
        args = ["gsc", "sc-domain:a.example", "--before", before, "--after", after, "--credentials", str(key)]
        return CliRunner().invoke(app, args)

    assert "START:END" in gsc("2026-10-01", "2026-11-01:2026-11-28").output
    assert "ends before it starts" in gsc("2026-10-28:2026-10-01", "2026-11-01:2026-11-28").output
    unequal = gsc("2026-10-01:2026-10-31", "2026-11-01:2026-11-28")
    assert unequal.exit_code == 2 and "31 and 28 days" in unequal.output
