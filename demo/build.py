"""Runs the CLI against the demo website and builds the demo page from its real output.

Usage: python demo/build.py <out-dir>   (with demo/server.py running on port 8099)
"""

import html
import json
import re
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

HERE = Path(__file__).parent
LOCAL = "http://127.0.0.1:8099"
SHOWN = "https://www.fernway.example"  # how the demo site is named on the page


def run(args: list[str]) -> tuple[str, int]:
    # Fixed arguments from this script only; runs the CLI installed in this environment.
    done = subprocess.run(["seo-audit", *args], capture_output=True, text=True, timeout=180)  # noqa: S603, S607
    return (done.stdout + done.stderr).replace(LOCAL, SHOWN), done.returncode


def colour(text: str) -> str:
    out = []
    for line in html.escape(text).splitlines():
        line = re.sub(r"(https://www\.fernway\.example\S*)", r'<span class="url">\1</span>', line)
        line = re.sub(r"^(  - )(error)", r'\1<span class="bad">\2</span>', line)
        line = re.sub(r"^(  - )(warning)", r'\1<span class="warn">\2</span>', line)
        line = re.sub(r"^(  - )(notice)", r'\1<span class="dim">\2</span>', line)
        out.append(line)
    return "\n".join(out)


def block(command: str, output: str, code: int) -> str:
    return (
        f'<pre class="term"><span class="cmd">$ {html.escape(command)}</span>\n{colour(output)}\n'
        f'<span class="dim">(exit code {code})</span></pre>'
    )


def main() -> None:
    out = Path(sys.argv[1])
    out.mkdir(parents=True, exist_ok=True)
    report_json, report_html = out / "report.json", out / "report.html"
    crawl, crawl_code = run(
        [
            "crawl", f"{LOCAL}/", "--max-pages", "60", "--redirect-map", str(HERE / "redirect-map.csv"),
            "--json", str(report_json), "--html", str(report_html),
        ]
    )  # fmt: skip
    crawl = crawl.replace(str(report_html), "report.html")
    redirects, redirects_code = run(["redirects", str(HERE / "redirect-map.csv")])
    for f in (report_json, report_html):
        f.write_text(f.read_text().replace(LOCAL, SHOWN))
    data = json.loads(report_json.read_text())

    page = (HERE / "index.html").read_text()
    page = page.replace("{{SCORE}}", str(data["score"]))
    page = page.replace("{{PAGES}}", str(len(data["pages"])))
    for sev in ("error", "warning", "notice"):
        page = page.replace("{{" + sev.upper() + "S}}", str(data["counts"][sev]))
    page = page.replace(
        "{{CRAWL}}",
        block(
            f"seo-audit crawl {SHOWN}/ --redirect-map redirect-map.csv --html report.html", crawl, crawl_code
        ),
    )
    page = page.replace(
        "{{REDIRECTS}}", block("seo-audit redirects redirect-map.csv", redirects, redirects_code)
    )
    page = page.replace("{{WHEN}}", datetime.now(UTC).strftime("%d %b %Y, %H:%M UTC"))
    (out / "index.html").write_text(page)
    (out / "demo.css").write_text((HERE / "demo.css").read_text())
    (out / "redirect-map.csv").write_text((HERE / "redirect-map.csv").read_text().replace(LOCAL, SHOWN))
    print(f"score {data['score']}, {len(data['pages'])} pages, counts {data['counts']}")


if __name__ == "__main__":
    main()
