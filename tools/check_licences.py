"""Fails if an installed package has a licence that could require us to publish our own code,
or states no licence at all. Run it after installing the Python and web packages.

    python -m tools.check_licences
"""

import json
import re
import sys
from collections.abc import Iterator
from importlib.metadata import distributions
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BLOCKED = re.compile(
    r"\bA?GPL|GNU (?:Affero )?General Public|SSPL|BUSL|Business Source|UNLICENSED", re.I
)

# Packages a person has checked by hand: name, then why it is allowed.
ALLOWED: dict[str, str] = {}


def is_blocked(licence: str) -> bool:
    """A choice such as "MIT OR GPL-3.0" is fine if one option is fine."""
    options = re.split(r"\s+OR\s+", licence.strip("() "))
    return all(not option.strip() or BLOCKED.search(option) for option in options)


def python_packages() -> Iterator[tuple[str, str]]:
    for package in distributions():
        data = package.metadata
        classifiers = [c for c in data.get_all("Classifier") or [] if c.startswith("License ::")]
        first_line = (data.get("License") or "").strip().split("\n")[0]
        yield data["Name"], data.get("License-Expression") or " ".join(classifiers) or first_line


def web_packages(folder: Path) -> Iterator[tuple[str, str]]:
    lock = json.loads((folder / "package-lock.json").read_text(encoding="utf-8"))
    for path, entry in lock["packages"].items():
        if path:
            yield path.split("node_modules/")[-1], str(entry.get("license", ""))


def problems(packages: Iterator[tuple[str, str]]) -> list[str]:
    return sorted(
        f"{name}: {licence or 'no licence stated'}"
        for name, licence in packages
        if name not in ALLOWED and is_blocked(licence)
    )


def main() -> int:
    found = problems(python_packages()) + problems(web_packages(ROOT / "web"))
    print("\n".join(found) if found else "Every package has a licence we can use.")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
