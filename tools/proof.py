"""Shows which requirements are proved by tests that passed, and fails if a finished task is not.

A Python test names what it proves with @pytest.mark.proves("T-BRN-01").
A web test names it in its title, such as "keeps the total right [T-PLY-04]".
Checks that no test can make are recorded in docs/proofs/other-proof.md.

    python -m tools.proof reports/*.xml > proof.md
"""

import os
import re
import sys
import xml.etree.ElementTree as ElementTree
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

from tools.check_specs import REFERENCE, ROOT

SPEC_TEST = re.compile(r"^\| (T-([A-Z]{3})-\d{2}) \| ([^|]+) \| (.+?) \|$", re.M)
TASK = re.compile(r"^- \[([ x])\] \*\*(M(\d+)\.\d+)\*\* (.*)$", re.M)
OTHER = re.compile(
    r"^\| ((?:T-[A-Z]{3}-\d{2}|M\d+\.\d+)) \| ([^|]+) \| ([^|]+) \| (\d{4}-\d{2}-\d{2}) \|$", re.M
)
NAMED = re.compile(r"\[((?:T-[A-Z]{3}-\d{2}|M\d+\.\d+))\]")
ID = re.compile(r"T-[A-Z]{3}-\d{2}")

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


def read_reports(files: list[Path]) -> tuple[dict[str, Result], Result]:
    """Results for each named proof, and for all tests together."""
    named: dict[str, Result] = defaultdict(Result)
    total = Result()
    for file in files:
        # These files come from our own test run.
        for case in ElementTree.parse(file).iter("testcase"):  # noqa: S314
            names = set(NAMED.findall(case.get("name", "")))
            for item in case.iter("property"):
                if item.get("name") == "proves":
                    names.add(item.get("value", ""))
            for result in [total, *(named[name] for name in names)]:
                if case.find("failure") is not None or case.find("error") is not None:
                    result.failed += 1
                elif case.find("skipped") is not None:
                    result.skipped += 1
                else:
                    result.passed += 1
    return dict(named), total


def unproved_tasks(tasks: str, results: dict[str, Result], other: set[str]) -> list[str]:
    problems: list[str] = []
    for ticked, task, milestone, text in TASK.findall(tasks):
        if ticked != "x" or int(milestone) < FIRST_MILESTONE_WITH_CODE:
            continue
        for name in ID.findall(text) or [task]:
            if name in other or (name in results and results[name].proved):
                continue
            state = str(results[name]) if name in results else "no test names it"
            problems.append(f"{task} is ticked, but {name} is not proved: {state}")
    return problems


def unknown_names(results: dict[str, Result], known: str) -> list[str]:
    return [
        f"A test claims to prove {name}, which does not exist"
        for name in sorted(results)
        if name not in known
    ]


def report(
    specs: str,
    tasks: str,
    results: dict[str, Result],
    total: Result,
    other: list[tuple[str, ...]],
    named: set[str],
) -> str:
    rows: list[tuple[bool, str]] = []
    waiting = 0
    done = {name: f"{how.strip()}, {who.strip()}, {date}" for name, how, who, date in other}
    for test, prefix, covers, method in SPEC_TEST.findall(specs):
        wanted = [f"{prefix}-{number}" for number in re.findall(r"\b\d{3}\b", covers)]
        proof = str(results[test]) if test in results else done.get(test)
        if proof is None:
            waiting += 1
            continue
        here = bool(named & {test, *wanted})
        rows.append(
            (here, f"| {', '.join(wanted) or covers.strip()} | {method} | {test} | {proof} |")
        )
    for _, task, _, text in TASK.findall(tasks):
        proof = str(results[task]) if task in results else done.get(task)
        if proof is not None:
            rows.append(
                (task in named, f"| {task} | {text.split(' *Check:*')[0]} | {task} | {proof} |")
            )

    head = (
        "| Requirement or task | What must be true | Test | Result |\n| --- | --- | --- | --- |\n"
    )
    mine = "\n".join(row for here, row in rows if here)
    rest = "\n".join(row for here, row in rows if not here)
    parts = [f"## Proof\n\nAll tests together: {total}."]
    parts.append(
        head + mine if mine else "No requirement named in this pull request has a test yet."
    )
    if rest:
        parts.append(
            "<details><summary>Everything else proved so far</summary>\n\n"
            f"{head}{rest}\n\n</details>"
        )
    parts.append(
        f"{waiting} tests in the approved specs are still to be written, "
        "with the features they cover."
    )
    return "\n\n".join(parts)


def main(arguments: list[str]) -> int:
    specs = "\n".join(
        p.read_text(encoding="utf-8") for p in sorted((ROOT / "docs/specs").glob("ES-*.md"))
    )
    tasks = (ROOT / "specs/TASKS.md").read_text(encoding="utf-8")
    other = OTHER.findall((ROOT / "docs/proofs/other-proof.md").read_text(encoding="utf-8"))
    results, total = read_reports([Path(name) for name in arguments])
    problems = [] if total.passed else ["No test results were found"]
    problems += unproved_tasks(tasks, results, {name for name, *_ in other})
    problems += unknown_names(results, specs + tasks)
    pull_request = os.environ.get("PR_TEXT", "")
    print(
        report(
            specs,
            tasks,
            results,
            total,
            other,
            set(REFERENCE.findall(pull_request)) | set(ID.findall(pull_request)),
        )
    )
    if problems:
        print("\n**Not proved**\n\n" + "\n".join(f"- {problem}" for problem in problems))
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
