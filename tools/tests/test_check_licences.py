import pytest

from tools.check_licences import is_blocked, problems


@pytest.mark.parametrize(
    "licence",
    [
        "GPL-3.0-only",
        "AGPL-3.0-or-later",
        "License :: OSI Approved :: GNU General Public License v3 (GPLv3)",
        "SSPL-1.0",
        "MIT AND GPL-2.0-only",
        "UNLICENSED",
        "",
    ],
)
def test_blocked(licence: str) -> None:
    assert is_blocked(licence)


@pytest.mark.parametrize(
    "licence", ["MIT", "Apache-2.0", "LGPL-3.0-or-later", "(MIT OR GPL-3.0-or-later)", "MPL-2.0"]
)
def test_allowed(licence: str) -> None:
    assert not is_blocked(licence)


def test_the_package_is_named() -> None:
    assert problems(iter([("good", "MIT"), ("bad", "GPL-3.0-only"), ("silent", "")])) == [
        "bad: GPL-3.0-only",
        "silent: no licence stated",
    ]
