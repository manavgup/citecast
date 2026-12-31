"""Fails if an installed Python package has a known vulnerability.

    python -m tools.audit

A person can accept one by its number, with the reason. It is removed when a fixed version exists.
"""

import subprocess
import sys

ACCEPTED = {
    # 2026-12-31. No fixed version of pillow yet. It needs ImageMath, which divides pictures by each
    # other. Only python-pptx uses pillow here, and we never read or make a picture with it.
    "CVE-2026-137940": "pillow, ImageMath",
}


def main() -> int:
    ignored = [part for number in ACCEPTED for part in ("--ignore-vuln", number)]
    return subprocess.run([sys.executable, "-m", "pip_audit", *ignored], check=False).returncode  # noqa: S603


if __name__ == "__main__":
    sys.exit(main())
