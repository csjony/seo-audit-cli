from pathlib import Path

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
