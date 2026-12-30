from pathlib import Path

from tools.proof import Result, read_reports, report, unknown_names, unproved_tasks

XML = """<testsuites><testsuite>
<testcase name="a"><properties><property name="proves" value="T-ABC-01"/></properties></testcase>
<testcase name="b [T-ABC-01]"><failure/></testcase>
<testcase name="c [T-ABC-02]"/>
<testcase name="d [T-ABC-03]"><skipped/></testcase>
<testcase name="e"/>
</testsuite></testsuites>"""
TICKED = "- [x] **M3.1** Build. *Check:* {}.\n"
SPEC = "| T-ABC-02 | 002, 004 | It stops |\n| T-ABC-09 | 009 | It waits |\n"


def results(tmp_path: Path) -> tuple[dict[str, Result], Result]:
    file = tmp_path / "r.xml"
    file.write_text(XML)
    return read_reports([file])


def test_results_are_gathered_by_name(tmp_path: Path) -> None:
    named, total = results(tmp_path)
    assert named["T-ABC-01"] == Result(1, 1, 0)
    assert named["T-ABC-02"] == Result(1, 0, 0)
    assert total == Result(3, 1, 1)


def test_a_ticked_task_needs_a_test_that_passed(tmp_path: Path) -> None:
    named, _ = results(tmp_path)
    assert unproved_tasks(TICKED.format("T-ABC-02"), named, set()) == []
    for name in ("T-ABC-01", "T-ABC-03", "T-ABC-09"):
        assert len(unproved_tasks(TICKED.format(name), named, set())) == 1
        assert unproved_tasks(TICKED.format(name), named, {name}) == []


def test_a_ticked_task_without_a_named_check_must_be_proved_itself() -> None:
    assert len(unproved_tasks(TICKED.format("it works"), {}, set())) == 1
    assert unproved_tasks(TICKED.format("it works"), {"M3.1": Result(1)}, set()) == []


def test_unticked_and_early_tasks_are_left_alone() -> None:
    tasks = "- [ ] **M3.1** Build. *Check:* T-ABC-09.\n- [x] **M0.1** Decide."
    assert unproved_tasks(tasks, {}, set()) == []


def test_a_made_up_name_is_reported() -> None:
    assert len(unknown_names({"T-ABC-77": Result(1)}, SPEC)) == 1


def test_the_table_puts_this_pull_request_first(tmp_path: Path) -> None:
    named, total = results(tmp_path)
    text = report(SPEC, "", named, total, [], {"ABC-004"})
    assert "| ABC-002, ABC-004 | It stops | T-ABC-02 | ✅ 1 passed |" in text.split("<details>")[0]
    assert "1 tests in the approved specs are still to be written" in text
