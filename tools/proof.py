"""Shows which requirements are proved by tests that passed, and fails if a finished task is not.

A Python test names what it proves with @pytest.mark.proves("T-BRN-01", "M2.6").
A web test names it in its title, such as "keeps the total right [T-PLY-04] [M5.1]".
A ticked task needs a test that names the task, and one for every spec test in its text.
Checks that no test can make are recorded in docs/proofs/other-proof.md.

    python -m tools.proof --python reports/python.xml --web reports/web.xml --job M2.1=success
"""

import argparse
import os
import re
import sys
import xml.etree.ElementTree as ElementTree
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path

from tools.check_specs import REFERENCE, ROOT, Task, read_tasks, visible

SPEC_ROW = re.compile(r"^\| (T-([A-Z]{3})-\d{2}) \| ([^|]+) \| (.+?) \|$", re.M)
SPEC_TEST = re.compile(r"\bT-[A-Z]{3}-\d{2}\b")
BRACKETS = re.compile(r"\[([^\]]*)\]")
OTHER_ROW = re.compile(r"^\| ([TM][^|]*) \|([^|]*)\|([^|]*)\|([^|]*)\|$", re.M)

# Milestones M0 and M1 were documents and throwaway proofs.
FIRST_MILESTONE_WITH_CODE = 2


@dataclass
class Result:
    passed: int = 0
    failed: int = 0
    skipped: int = 0

    @property
    def proved(self) -> bool:
        return self.passed > 0 and not self.failed and not self.skipped

    def __str__(self) -> str:
        parts = [f"{self.passed} passed"]
        parts += [f"{self.failed} failed"] if self.failed else []
        parts += [f"{self.skipped} not run"] if self.skipped else []
        return ("✅ " if self.proved else "❌ ") + ", ".join(parts)


@dataclass(frozen=True)
class Job:
    """A separate GitHub job that proves a task, such as a clean start."""

    outcome: str

    @property
    def proved(self) -> bool:
        return self.outcome in ("success", "github-only")

    def __str__(self) -> str:
        if self.outcome == "github-only":
            return "Runs on GitHub only"
        return "✅ GitHub job passed" if self.proved else f"❌ GitHub job: {self.outcome}"


@dataclass(frozen=True)
class ByHand:
    how: str
    who: str
    when: str
    proved: bool = True

    def __str__(self) -> str:
        return f"Recorded by {self.who} on {self.when}, not tested here: {self.how}"


type Proof = Result | Job | ByHand


def read_report(file: Path, *, names_in_titles: bool) -> tuple[dict[str, Result], Result] | None:
    """Results for each name, and for all tests. None if the tests did not run."""
    if not file.is_file():
        return None
    named: dict[str, Result] = {}
    total = Result()
    # This file comes from our own test run.
    for case in ElementTree.parse(file).iter("testcase"):  # noqa: S314
        names = {p.get("value", "") for p in case.iter("property") if p.get("name") == "proves"}
        if names_in_titles:
            # Only text that starts like a name counts. Python test titles hold test data instead.
            found = BRACKETS.findall(case.get("name", ""))
            names |= {text for text in found if re.match(r"T-|M\d", text)}
        for result in [total, *(named.setdefault(name, Result()) for name in names)]:
            if case.find("failure") is not None or case.find("error") is not None:
                result.failed += 1
            elif case.find("skipped") is not None:
                result.skipped += 1
            else:
                result.passed += 1
    return named, total


def add(a: Result, b: Result) -> Result:
    return Result(a.passed + b.passed, a.failed + b.failed, a.skipped + b.skipped)


def read_by_hand(text: str, known: set[str], today: date) -> tuple[dict[str, Proof], list[str]]:
    rows: dict[str, Proof] = {}
    problems: list[str] = []
    for row in OTHER_ROW.findall(text):
        name, how, who, when = (cell.strip() for cell in row)
        if name.startswith("Test or"):
            continue
        try:
            valid = date.fromisoformat(when) <= today
        except ValueError:
            valid = False
        if name in known and how and who and valid:
            rows[name] = ByHand(how, who, when)
        else:
            problems.append(f"other-proof.md: the row for {name} has a wrong name, date or gap")
    return rows, problems


def needed(task: Task) -> list[str]:
    return [task.name, *dict.fromkeys(SPEC_TEST.findall(task.text))]


def unproved_tasks(tasks: list[Task], proofs: dict[str, Proof]) -> list[str]:
    return [
        f"{task.name} is ticked, but {name} is not proved: {proofs.get(name, 'no test names it')}"
        for task in tasks
        if task.done and task.milestone >= FIRST_MILESTONE_WITH_CODE
        for name in needed(task)
        if name not in proofs or not proofs[name].proved
    ]


def table(rows: list[str]) -> str:
    head = ["| Requirement or task | What must be true | Test | Result |", "| --- " * 4 + "|"]
    return "\n".join(head + rows)


def report(
    specs: str, tasks: list[Task], proofs: dict[str, Proof], total: Result, named: set[str]
) -> str:
    named = named | {name for task in tasks if task.name in named for name in needed(task)}
    here: list[str] = []
    rest: list[str] = []
    waiting = 0

    def place(names: list[str], covers: str, what: str, test: str) -> None:
        mine = bool(named & {test, *names})
        if test in proofs or mine:
            row = f"| {covers} | {what} | {test} | {proofs.get(test, '⬜ No test yet')} |"
            (here if mine else rest).append(row)

    for test, prefix, covers, method in SPEC_ROW.findall(specs):
        wanted = [f"{prefix}-{number}" for number in re.findall(r"\b\d{3}\b", covers)]
        waiting += test not in proofs
        place(wanted, ", ".join(wanted) or covers.strip(), method, test)
    for task in tasks:
        if task.milestone >= FIRST_MILESTONE_WITH_CODE:
            place([], task.name, task.text.replace("*Check:*", "Check:"), task.name)

    parts = [f"All tests together: {total}."]
    if named or here:
        parts.append(table(here) if here else "This change names no requirement or built task.")
    if rest:
        summary = "Everything else with a result"
        parts.append(f"<details><summary>{summary}</summary>\n\n{table(rest)}\n\n</details>")
    parts.append(
        f"{waiting} tests in the approved specs are still to be written, "
        "with the features they cover."
    )
    return "\n\n".join(parts)


def main(arguments: list[str]) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--python", type=Path, action="append", required=True)
    parser.add_argument("--web", type=Path, required=True)
    parser.add_argument("--job", action="append", default=[], metavar="TASK=OUTCOME")
    options = parser.parse_args(arguments)

    spec_files = sorted((ROOT / "docs/specs").glob("ES-*.md"))
    specs = "\n".join(p.read_text(encoding="utf-8") for p in spec_files)
    tasks = read_tasks((ROOT / "specs/TASKS.md").read_text(encoding="utf-8"))
    known = {row[0] for row in SPEC_ROW.findall(specs)} | {task.name for task in tasks}
    by_hand, problems = read_by_hand(
        (ROOT / "docs/proofs/other-proof.md").read_text(encoding="utf-8"),
        known,
        datetime.now(UTC).date(),
    )

    # A real result always replaces a row written by hand.
    proofs = by_hand
    total = Result()
    tested: dict[str, Result] = {}
    reports = [(f"Python ({file.stem})", file, False) for file in options.python]
    for label, file, titles in [*reports, ("web", options.web, True)]:
        found = read_report(file, names_in_titles=titles)
        if found is None or not found[1].passed:
            problems.append(f"The {label} tests did not run")
            continue
        total = add(total, found[1])
        for name, result in found[0].items():
            tested[name] = add(tested.get(name, Result()), result)
    proofs.update(tested)
    for job in options.job:
        name, _, outcome = job.partition("=")
        proofs[name] = Job(outcome or "no result")

    unknown = sorted(proofs.keys() - known)
    problems += [f"Something claims to prove {name}, which does not exist" for name in unknown]
    problems += unproved_tasks(tasks, proofs)

    text = visible(os.environ.get("PR_TEXT", ""))
    commit = os.environ.get("COMMIT", "")[:7]
    print("<!-- proof -->\n## Proof" + (f" for {commit}" if commit else ""))
    if problems:
        print("\n**❌ Not proved**\n\n" + "\n".join(f"- {problem}" for problem in problems))
    named = set(REFERENCE.findall(text)) | set(SPEC_TEST.findall(text))
    print("\n" + report(specs, tasks, proofs, total, named))
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
