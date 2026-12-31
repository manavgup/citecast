import base64
from pathlib import Path

import pytest

from tools.evidence import LONGEST_LOG, logs, main, proof_table

GOOD = '<testsuite><testcase classname="a.test_x" name="works"/></testsuite>'
BAD = '<testsuite><testcase classname="a" name="b"><failure/></testcase></testsuite>'
SKIPPED = '<testsuite><testcase classname="a" name="b"><skipped/></testcase></testsuite>'


def make(folder: Path, *, leave_out: str = "", python: str = GOOD, job: str = "success") -> int:
    files = {
        "parts/screens/01 Start page, phone.png": b"picture",
        "parts/logs/01 Checks.log": b"ready <script>alert(1)</script>",
        "proof.md": b"<!-- proof -->\n## Proof\n\n| A | B |\n| --- | --- |\n| c | d |\n",
        "python.xml": python.encode(),
        "web.xml": GOOD.encode(),
    }
    for name, content in files.items():
        if name != leave_out:
            (folder / name).parent.mkdir(parents=True, exist_ok=True)
            (folder / name).write_bytes(content)
    arguments = ["--folder", "parts", "--proof", "proof.md", "--python", "python.xml"]
    arguments += ["--web", "web.xml", "--out", "evidence.html"]
    paths = [str(folder / a) if not a.startswith("--") else a for a in arguments]
    return main([*paths, "--job", f"Python={job}"])


def test_a_complete_page_holds_everything_in_one_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TITLE", "Fix <b>bold</b>")
    assert make(tmp_path) == 0
    page = (tmp_path / "evidence.html").read_text(encoding="utf-8")
    assert base64.b64encode(b"picture").decode() in page
    assert "All 2 tests passed, and so did these GitHub checks: Python." in page
    assert "&lt;script&gt;" in page and "<script" not in page
    assert "Fix &lt;b&gt;" in page and "<b>bold" not in page


@pytest.mark.parametrize(
    "leave_out",
    ["parts/screens/01 Start page, phone.png", "parts/logs/01 Checks.log", "proof.md", "web.xml"],
)
def test_a_missing_part_fails_and_is_said_on_the_page(tmp_path: Path, leave_out: str) -> None:
    assert make(tmp_path, leave_out=leave_out) == 1
    page = (tmp_path / "evidence.html").read_text(encoding="utf-8")
    assert 'class="bad"' in page and "tests passed, and" not in page


@pytest.mark.parametrize("change", [{"python": BAD}, {"python": SKIPPED}, {"job": "failure"}])
def test_anything_that_did_not_pass_fails_the_page(tmp_path: Path, change: dict[str, str]) -> None:
    assert make(tmp_path, **change) == 1


def test_a_proof_table_that_stopped_half_way_fails_the_page(tmp_path: Path) -> None:
    make(tmp_path)
    (tmp_path / "proof.md").write_text("<!-- proof -->\n## Proof\n", encoding="utf-8")
    assert make(tmp_path, leave_out="proof.md") == 1


def test_a_long_log_says_what_was_left_out(tmp_path: Path) -> None:
    (tmp_path / "logs").mkdir()
    lines = "\n".join(f"line {n}" for n in range(LONGEST_LOG + 5))
    (tmp_path / "logs" / "1 Long.log").write_text(lines, encoding="utf-8")
    (tmp_path / "logs" / "2 Empty.log").write_text("\n", encoding="utf-8")
    (shown,) = logs(tmp_path)
    assert f"The last {LONGEST_LOG} of {LONGEST_LOG + 5} lines" in shown
    assert "line 4\n" not in shown and "line 5\n" in shown


def test_the_proof_table_becomes_a_table() -> None:
    page = proof_table("<!-- x -->\n**Not proved**\n\n| A |\n| --- |\n| <i> |\n\nEnd")
    assert "<th>A</th>" in page and "<td>&lt;i&gt;</td>" in page and "<p>End</p>" in page
