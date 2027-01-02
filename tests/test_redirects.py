import asyncio
from pathlib import Path

import httpx
import pytest
import respx

from seo_audit.redirects import MapError, check_map, load_map


def run(rows):
    async def go():
        async with httpx.AsyncClient() as client:
            return await check_map(rows, client=client)

    return asyncio.run(go())


@respx.mock
def test_judges_each_redirect():
    r = respx
    r.get("https://old.example/good").respond(301, headers={"location": "https://new.example/good"})
    r.get("https://new.example/good").respond(200)

    r.get("https://old.example/temp").respond(302, headers={"location": "https://new.example/temp"})
    r.get("https://new.example/temp").respond(200)

    r.get("https://old.example/chain").respond(301, headers={"location": "/hop"})
    r.get("https://old.example/hop").respond(301, headers={"location": "https://new.example/chain"})
    r.get("https://new.example/chain").respond(200)

    r.get("https://old.example/wrong").respond(301, headers={"location": "https://new.example/"})
    r.get("https://new.example/").respond(200)

    r.get("https://old.example/dead").respond(301, headers={"location": "https://new.example/dead"})
    r.get("https://new.example/dead").respond(404)

    r.get("https://old.example/loop").respond(301, headers={"location": "https://old.example/loop2"})
    r.get("https://old.example/loop2").respond(301, headers={"location": "https://old.example/loop"})

    r.get("https://old.example/none").respond(200)

    results = {
        c.source.rsplit("/", 1)[1]: c.problems
        for c in run(
            [
                ("https://old.example/good", "https://new.example/good"),
                ("https://old.example/temp", "https://new.example/temp"),
                ("https://old.example/chain", "https://new.example/chain"),
                ("https://old.example/wrong", "https://new.example/right"),
                ("https://old.example/dead", "https://new.example/dead"),
                ("https://old.example/loop", "https://new.example/loop"),
                ("https://old.example/none", "https://new.example/none"),
            ]
        )
    }
    assert results["good"] == []
    assert results["temp"] == ["Temporary redirect (302); use 301 so rankings move"]
    assert results["chain"] == ["Redirect chain of 2 hops; point it straight at the new URL"]
    assert results["wrong"] == ["Ends at https://new.example/, expected https://new.example/right"]
    assert results["dead"] == ["Final page answers 404"]
    assert results["loop"] == ["Redirect loop"]
    assert results["none"][0] == "Answers 200, not a permanent redirect (301)"


def test_load_map_skips_headers_and_blank_rows(tmp_path: Path):
    f = tmp_path / "map.csv"
    f.write_text("from,to\nhttps://a/1,https://b/1\n\n https://a/2 , https://b/2 \n", encoding="utf-8")
    assert load_map(f) == [("https://a/1", "https://b/1"), ("https://a/2", "https://b/2")]


def test_load_map_reads_what_excel_saves_and_refuses_half_a_row(tmp_path: Path):
    f = tmp_path / "map.csv"
    f.write_bytes(b"\xef\xbb\xbfOld URL;New URL;Note\r\nhttps://a/1;https://b/1;ok\r\n;;\r\n")
    assert load_map(f) == [("https://a/1", "https://b/1")]
    f.write_text("https://a/1,https://b/1\nhttps://a/2\n")
    with pytest.raises(MapError, match="line 2"):
        load_map(f)
    f.write_text("from,to\n")
    with pytest.raises(MapError, match="no redirects"):
        load_map(f)
