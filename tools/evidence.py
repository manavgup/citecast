"""Builds the evidence page for a pull request: one HTML file with pictures, logs and test results.

python -m tools.evidence --folder reports/evidence --proof proof.md --python reports/python.xml
    --web reports/web.xml --job "Python=success" --out evidence.html

Everything on the page comes from files that the same run made. It fails, and says so on the page,
if there is no picture of the app, no log, or if anything it shows did not pass.
"""

import argparse
import base64
import os
import re
import sys
import xml.etree.ElementTree as ElementTree
from datetime import UTC, datetime
from html import escape
from pathlib import Path

LONGEST_LOG = 150  # lines
COLOUR = re.compile(r"\x1b\[[0-9;]*m")
STYLE = """
:root{color-scheme:light dark;--line:#8884;--soft:#8881;--good:#16713a;--bad:#b3261e}
@media(prefers-color-scheme:dark){:root{--good:#6fd394;--bad:#ff9a90}}
*{box-sizing:border-box}
body{font:16px/1.5 system-ui,sans-serif;max-width:60rem;margin:0 auto;padding:1.25rem}
h1{font-size:1.5rem;line-height:1.25;margin:.25rem 0}h2{font-size:1.2rem;margin:2.25rem 0 .5rem}
p{margin:.5rem 0}.quiet{opacity:.75;font-size:.9rem}
.good{color:var(--good)}.bad{color:var(--bad);font-weight:600}
figure{margin:1rem 0}figcaption{font-size:.9rem;margin-bottom:.35rem}
figure img{display:block;max-width:100%;max-height:36rem;border:1px solid var(--line)}
pre{background:var(--soft);border:1px solid var(--line);padding:.75rem;overflow-x:auto;
font:13px/1.45 ui-monospace,monospace;margin:.5rem 0}
.wide{overflow-x:auto}table{border-collapse:collapse;font-size:.9rem;width:100%}
td,th{border-bottom:1px solid var(--line);padding:.4rem .5rem;text-align:left;vertical-align:top}
summary{cursor:pointer;padding:.35rem 0}a{color:inherit}
"""


def title_of(file: Path) -> str:
    """ "02 Start page, phone.png" is shown as "Start page, phone"."""
    return re.sub(r"^\d+ ", "", file.stem)


def pictures(folder: Path) -> list[str]:
    found: list[str] = []
    for file in sorted((folder / "screens").glob("*.png")):
        data = base64.b64encode(file.read_bytes()).decode()
        name = escape(title_of(file))
        image = f'<img alt="{name}" src="data:image/png;base64,{data}">'
        found.append(f"<figure><figcaption>{name}</figcaption>{image}</figure>")
    return found


def logs(folder: Path) -> list[str]:
    found: list[str] = []
    for file in sorted((folder / "logs").glob("*.log")):
        lines = COLOUR.sub("", file.read_text(encoding="utf-8", errors="replace")).splitlines()
        if not any(line.strip() for line in lines):
            continue
        left_out = len(lines) - LONGEST_LOG
        note = f'<p class="quiet">The last {LONGEST_LOG} of {len(lines)} lines.</p>'
        body = escape("\n".join(lines[-LONGEST_LOG:]))
        name = escape(title_of(file))
        found.append(
            f"<details open><summary>{name}</summary>"
            f"{note if left_out > 0 else ''}<pre>{body}</pre></details>"
        )
    return found


def tests(file: Path, label: str) -> tuple[str, int, int]:
    """Every test by name, how many ran, and how many did not pass."""
    if not file.is_file():
        return f'<p class="bad">The {label} tests did not run.</p>', 0, 1
    rows: list[str] = []
    bad = 0
    for case in ElementTree.parse(file).iter("testcase"):  # noqa: S314
        result, kind = "Passed", "good"
        for problem in ("failure", "error", "skipped"):
            if case.find(problem) is not None:
                result, kind = ("Not run" if problem == "skipped" else "Failed"), "bad"
        bad += kind == "bad"
        name = f"{case.get('classname', '').split('.')[-1]}: {case.get('name', '')}"
        rows.append(f'<tr><td>{escape(name)}</td><td class="{kind}">{result}</td></tr>')
    summary = f"{label}: {len(rows)} tests, {bad} that did not pass"
    table = f'<div class="wide"><table>{"".join(rows)}</table></div>'
    is_open = " open" if bad else ""
    page = f"<details{is_open}><summary>{summary}</summary>{table}</details>"
    return page, len(rows), bad if rows else 1


def proof_table(markdown: str) -> str:
    """The proof table is our own Markdown: headings, lists, tables and one fold."""
    page: list[str] = []
    rows: list[str] = []

    def end_table() -> None:
        if rows:
            page.append(f'<div class="wide"><table>{"".join(rows)}</table></div>')
            rows.clear()

    for line in re.sub(r"<!--.*?-->", "", markdown, flags=re.S).splitlines():
        line = line.strip()
        if line.startswith("|"):
            if not re.fullmatch(r"[| -]+", line):
                tag = "td" if rows else "th"
                cells = [escape(cell.strip()) for cell in line.strip("|").split("|")]
                rows.append("<tr>" + "".join(f"<{tag}>{c}</{tag}>" for c in cells) + "</tr>")
            continue
        end_table()
        if fold := re.fullmatch(r"<details><summary>(.*)</summary>", line):
            page.append(f"<details><summary>{escape(fold[1])}</summary>")
        elif line == "</details>":
            page.append(line)
        elif line and not line.startswith("## "):
            page.append(f"<p>{escape(line.replace('**', ''))}</p>")
    end_table()
    return "\n".join(page)


def build(options: argparse.Namespace, *, title: str, commit: str, run: str) -> tuple[str, bool]:
    shown, written = pictures(options.folder), logs(options.folder)
    results = [tests(file, f"Python ({file.stem})") for file in options.python]
    results.append(tests(options.web, "Web"))
    count = sum(ran for _, ran, _ in results)
    proof = options.proof.read_text(encoding="utf-8") if options.proof.is_file() else ""

    jobs = [job.partition("=") for job in options.job]
    problems = [
        f"Check “{name}”: {result or 'no result'}"
        for name, _, result in jobs
        if result != "success"
    ]
    problems += [] if shown else ["There is no picture of the app."]
    problems += [] if written else ["There is no log from the running app."]
    problems += (
        ["Some tests did not pass or did not run."] if any(bad for *_, bad in results) else []
    )
    problems += ["The proof table is missing."] if "<td>" not in proof_table(proof) else []
    problems += ["The proof table shows something not proved."] if "**❌" in proof else []

    if problems:
        verdict = "".join(f'<p class="bad">{escape(problem)}</p>' for problem in problems)
    else:
        verdict = (
            f'<p class="good">All {count} tests passed, and so did these '
            f"checks: {escape(', '.join(name for name, _, _ in jobs))}.</p>"
        )
    made = datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC")
    where = f'<a href="{escape(run, quote=True)}">GitHub run</a>' if run else "Not made on GitHub"
    none = '<p class="bad">None.</p>'
    page = f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Evidence: {escape(title)}</title><style>{STYLE}</style></head><body>
<p class="quiet">Citecast evidence</p><h1>{escape(title)}</h1>
<p class="quiet">Commit {escape(commit[:7] or "unknown")} · {made} · {where}</p>
{verdict}
<p class="quiet">The other checks, such as security, are shown on the pull request.</p>
<h2>The app, as it looked in this run</h2>{"".join(shown) or none}
<h2>What it did</h2>{"".join(written) or none}
<h2>What this change proves</h2>{proof_table(proof) or none}
<h2>Every test</h2>{"".join(page for page, *_ in results)}
<p class="quiet">Made by tools/evidence.py from files this run produced.
The independent review is a comment on the pull request.</p>
</body></html>
"""
    return page, not problems


def main(arguments: list[str]) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--python", type=Path, action="append", required=True)
    for name in ("folder", "proof", "web", "out"):
        parser.add_argument(f"--{name}", type=Path, required=True)
    parser.add_argument("--job", action="append", required=True, metavar="NAME=RESULT")
    options = parser.parse_args(arguments)
    page, good = build(
        options,
        title=os.environ.get("TITLE", "") or "A change to main",
        commit=os.environ.get("COMMIT", ""),
        run=os.environ.get("RUN", ""),
    )
    options.out.write_text(page, encoding="utf-8")
    print(f"{options.out}: {'complete' if good else 'something is missing or did not pass'}")
    return 0 if good else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
