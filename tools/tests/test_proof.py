from datetime import date
from pathlib import Path

import pytest

from tools.check_specs import read_tasks, visible
from tools.proof import (
    ByHand,
    Job,
    Proof,
    Result,
    main,
    read_by_hand,
    read_report,
    report,
    unproved_tasks,
)

XML = """<testsuites><testsuite>
<testcase name="a"><properties><property name="proves" value="T-ABC-01"/></properties></testcase>
<testcase name="b"><properties><property name="proves" value="T-ABC-01"/></properties><failure/>
</testcase>
<testcase name="c [T-ABC-02] [M3.1]"/>
<testcase name="d [T-ABC-03]"><skipped/></testcase>
<testcase name="e [some data]"/>
</testsuite></testsuites>"""
SPEC = "| T-ABC-02 | 002, 004 | It stops |\n| T-ABC-09 | 009 | It waits |\n"
OK = Result(1)


def task(check: str, box: str = "x") -> str:
    return f"- [{box}] **M3.1** Build. *Check:* {check}.\n"


def missing(text: str, **proofs: Proof) -> int:
    found: dict[str, Proof] = {k.replace("_", "-"): v for k, v in proofs.items()}
    if "M31" in found:
        found["M3.1"] = found.pop("M31")
    return len(unproved_tasks(read_tasks(text), found))


def test_results_are_gathered_by_name(tmp_path: Path) -> None:
    file = tmp_path / "r.xml"
    file.write_text(XML)
    web = read_report(file, names_in_titles=True)
    assert web
    named, total = web
    assert named["T-ABC-01"] == Result(1, 1, 0)
    assert set(named) == {"T-ABC-01", "T-ABC-02", "M3.1", "T-ABC-03"}
    assert total == Result(3, 1, 1)
    python = read_report(file, names_in_titles=False)
    assert python and set(python[0]) == {"T-ABC-01"}
    assert read_report(tmp_path / "none.xml", names_in_titles=True) is None


def test_a_ticked_task_needs_its_own_test_and_every_spec_test() -> None:
    both = task("T-ABC-02 and T-ABC-03")
    assert missing(both) == 3
    assert missing(both, T_ABC_02=OK, T_ABC_03=OK) == 1
    assert missing(both, M31=OK, T_ABC_02=OK) == 1
    assert missing(both, M31=OK, T_ABC_02=OK, T_ABC_03=OK) == 0


@pytest.mark.parametrize("bad", [Result(1, 1), Result(1, 0, 1), Result(), Job("failure")])
def test_a_result_that_is_not_a_clean_pass_is_no_proof(bad: Proof) -> None:
    assert missing(task("it works"), M31=bad) == 1


def test_a_task_is_read_whatever_way_it_is_ticked_or_wrapped() -> None:
    assert missing(task("T-ABC-02", box="X")) == 2
    assert missing("- [x] **M3.1** Build. *Check:* T-ABC-02\n  and T-ABC-03.\n") == 3
    assert missing(task("T-ABC-09", box=" ")) == 0
    assert missing("- [x] **M0.1** Decide.") == 0


@pytest.mark.parametrize(
    "row",
    [
        "| T-ABC-02 |  | Ana | 2026-01-01 |",
        "| T-ABC-02 | By ear |  | 2026-01-01 |",
        "| T-ABC-02 | By ear | Ana | 9999-99-99 |",
        "| T-ABC-02 | By ear | Ana | 2026-01-03 |",
        "| T-ABC-77 | By ear | Ana | 2026-01-01 |",
    ],
)
def test_a_weak_row_written_by_hand_is_refused(row: str) -> None:
    rows, problems = read_by_hand(row, {"T-ABC-02"}, date(2026, 1, 2))
    assert rows == {} and len(problems) == 1


def test_a_good_row_written_by_hand_says_so() -> None:
    good = "| T-ABC-02 | By ear | Ana | 2026-01-01 |"
    rows, problems = read_by_hand(good, {"T-ABC-02"}, date(2026, 1, 2))
    assert problems == [] and "not tested here" in str(rows["T-ABC-02"])


def test_the_table_shows_what_this_change_names_even_without_a_test() -> None:
    tasks = read_tasks(task("T-ABC-02"))
    top = report(SPEC, tasks, {"T-ABC-02": OK}, OK, {"ABC-009"}).split("<details>")[0]
    assert "| ABC-009 | It waits | T-ABC-09 | ⬜ No test yet |" in top
    assert "T-ABC-02" not in top
    top = report(SPEC, tasks, {"T-ABC-02": OK}, OK, {"M3.1"}).split("<details>")[0]
    assert "| ABC-002, ABC-004 | It stops | T-ABC-02 | ✅ 1 passed |" in top


def test_hidden_comments_name_nothing() -> None:
    assert visible("Adds it <!-- For example\nM2.1 --> now <!-- unclosed M2.2") == "Adds it  now "


def test_missing_results_are_reported(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["--python", "none.xml", "--web", "none.xml"]) == 1
    text = capsys.readouterr().out
    assert "The Python (none) tests did not run" in text and "The web tests did not run" in text


def test_a_row_written_by_hand_reads_clearly() -> None:
    assert str(ByHand("By ear", "Ana", "2026-01-01")).startswith("Recorded by Ana on 2026-01-01")
