"""Checks that requirements, tests and tasks stay linked.

python -m tools.check_specs              check the documents
python -m tools.check_specs --pr-text    also check the pull request text in PR_TEXT
"""

import os
import re
import sys
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REQUIREMENT_ROW = re.compile(r"^\| ([A-Z]{3})-(\d{3}) \|", re.M)
TEST_ROW = re.compile(r"^\| (T-[A-Z]{3}-\d{2}) \| ([^|]+) \|", re.M)
PREFIX = re.compile(r"^\| Requirement prefix \| ([A-Z]{3}) \|", re.M)
TASK = re.compile(r"\s*- \[([ xX])\] \*\*(M(\d+)\.\d+)\*\* (.*)")
BOX = re.compile(r"^\s*[-*+] \[[ xX]\]", re.M)
LINK = re.compile(r"\]\((?!https?://|mailto:|#)([^)#\s]+)")
REFERENCE = re.compile(r"\b(?:[A-Z]{3}-\d{3}|M\d+\.\d+|D\d+)\b")


@dataclass(frozen=True)
class Task:
    name: str
    milestone: int
    done: bool
    text: str


def read_tasks(text: str) -> list[Task]:
    """A task runs to the next blank line, heading or list item, so wrapped lines are kept."""
    tasks: list[Task] = []
    open_task = False
    for line in text.splitlines():
        if found := TASK.fullmatch(line):
            box, name, milestone, words = found.groups()
            tasks.append(Task(name, int(milestone), box != " ", words))
            open_task = True
        elif not line.strip() or re.match(r"\s*([-*+#|]|\d+\.)", line):
            open_task = False
        elif open_task:
            last = tasks.pop()
            joined = f"{last.text} {line.strip()}"
            tasks.append(Task(last.name, last.milestone, last.done, joined))
    return tasks


def visible(text: str) -> str:
    """Pull request text without hidden comments, such as those in the template."""
    return re.sub(r"<!--.*?(-->|\Z)", "", text, flags=re.S)


def check_spec(name: str, text: str) -> list[str]:
    prefix_row = PREFIX.search(text)
    if not prefix_row:
        return [f"{name}: no requirement prefix"]
    prefix = prefix_row[1]
    problems: list[str] = []
    found = REQUIREMENT_ROW.findall(text)
    numbers = {number for _, number in found}
    if not numbers:
        problems.append(f"{name}: no requirements found")
    problems += [f"{name}: {p}-{n} has the wrong prefix" for p, n in found if p != prefix]
    problems += [
        f"{name}: {prefix}-{n} is defined twice" for (_, n), c in Counter(found).items() if c > 1
    ]

    covered: set[str] = set()
    rows = TEST_ROW.findall(text)
    problems += [
        f"{name}: {t} is defined twice" for t, c in Counter(t for t, _ in rows).items() if c > 1
    ]
    for test, covers in rows:
        for number in re.findall(r"\b\d{3}\b", covers):
            covered.add(number)
            if number not in numbers:
                problems.append(f"{name}: {test} covers {prefix}-{number}, which does not exist")
    problems += [f"{name}: {prefix}-{n} has no test" for n in sorted(numbers - covered)]
    return problems


def check_tasks(tasks: str, specs: dict[str, str]) -> list[str]:
    defined = {test for text in specs.values() for test, _ in TEST_ROW.findall(text)}
    used = set(re.findall(r"\bT-[A-Z]{3}-\d{2}\b", tasks))
    problems = [f"TASKS.md: {test} has no task" for test in sorted(defined - used)]
    problems += [f"TASKS.md: {test} is not in any spec" for test in sorted(used - defined)]
    parsed = read_tasks(tasks)
    counts = Counter(task.name for task in parsed)
    problems += [f"TASKS.md: {task} is used twice" for task, count in counts.items() if count > 1]
    if len(BOX.findall(tasks)) != len(parsed):
        problems.append("TASKS.md: a tick box is not written as '- [ ] **M1.1** Text'")
    return problems


def check_links(root: Path) -> list[str]:
    files = [root / "README.md", *(root / "docs").rglob("*.md"), *(root / "specs").rglob("*.md")]
    return [
        f"{file.relative_to(root)}: broken link to {link}"
        for file in files
        for link in LINK.findall(file.read_text(encoding="utf-8"))
        if not (file.parent / link).exists()
    ]


def check_pull_request(text: str, known: str) -> list[str]:
    named = set(REFERENCE.findall(visible(text)))
    if not named:
        return ["Pull request: name a requirement (PLY-001), task (M2.1) or decision (D21)"]
    return [
        f"Pull request: {name} does not exist"
        for name in sorted(named - set(REFERENCE.findall(known)))
    ]


def main(arguments: list[str]) -> int:
    specs = {
        p.name: p.read_text(encoding="utf-8") for p in sorted((ROOT / "docs/specs").glob("ES-*.md"))
    }
    tasks = (ROOT / "specs/TASKS.md").read_text(encoding="utf-8")
    problems = [] if specs else ["No specs found in docs/specs"]
    for name, text in specs.items():
        problems += check_spec(name, text)
    problems += check_tasks(tasks, specs) + check_links(ROOT)
    if "--pr-text" in arguments:
        decisions = (ROOT / "docs/decisions/log.md").read_text(encoding="utf-8")
        problems += check_pull_request(
            os.environ.get("PR_TEXT", ""), "\n".join([tasks, decisions, *specs.values()])
        )
    print("\n".join(problems) if problems else "Specs, tests, tasks and links agree.")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
