from pathlib import Path

from tools.check_specs import check_links, check_pull_request, check_spec, check_tasks, main

GOOD = """| Requirement prefix | ABC |
| ABC-001 | It plays. |
| ABC-002 | It stops. |
| T-ABC-01 | 001, 002 | Play and stop |
"""


def test_a_linked_spec_passes() -> None:
    assert check_spec("s", GOOD) == []
    assert check_tasks("- [ ] **M1.1** Build. *Check:* T-ABC-01.", {"s": GOOD}) == []


def test_a_requirement_without_a_test_fails() -> None:
    assert check_spec("s", GOOD.replace("001, 002", "001")) == ["s: ABC-002 has no test"]


def test_a_test_for_a_missing_requirement_fails() -> None:
    assert check_spec("s", GOOD.replace("001, 002", "001, 002, 009")) == [
        "s: T-ABC-01 covers ABC-009, which does not exist"
    ]


def test_a_reused_requirement_id_fails() -> None:
    assert "s: ABC-001 is defined twice" in check_spec("s", GOOD + "| ABC-001 | Again. |\n")


def test_a_test_without_a_task_and_a_reused_task_fail() -> None:
    tasks = "- [ ] **M1.1** One.\n- [x] **M1.1** Two. *Check:* T-ABC-09."
    assert check_tasks(tasks, {"s": GOOD}) == [
        "TASKS.md: T-ABC-01 has no task",
        "TASKS.md: T-ABC-09 is not in any spec",
        "TASKS.md: M1.1 is used twice",
    ]


def test_a_broken_link_fails(tmp_path: Path) -> None:
    (tmp_path / "README.md").write_text("[a](docs/a.md) [web](https://example.com)")
    assert check_links(tmp_path) == ["README.md: broken link to docs/a.md"]


def test_a_pull_request_must_name_something_that_exists() -> None:
    assert check_pull_request("Adds ABC-001", GOOD) == []
    assert len(check_pull_request("Fixes things", GOOD)) == 1
    assert check_pull_request("Adds ABC-099", GOOD) == ["Pull request: ABC-099 does not exist"]


def test_the_documents_in_this_repository_agree() -> None:
    assert main([]) == 0
