"""The one-command start: who can reach it, and which settings it passes on."""

import re

from tools.check_specs import ROOT

COMPOSE = (ROOT / "compose.yaml").read_text(encoding="utf-8")
EXAMPLE = (ROOT / ".env.example").read_text(encoding="utf-8")


def test_only_this_machine_can_reach_it() -> None:
    ports = re.findall(r"ports: \[(.*)\]", COMPOSE)
    assert len(ports) == COMPOSE.count("ports:") == 3
    assert all(re.fullmatch(r'"127\.0\.0\.1:\d+:\d+"', port) for port in ports)


def test_every_setting_in_the_example_is_passed_on() -> None:
    named = re.findall(r"^((?:MODEL|EMBEDDING)_\w+)=", EXAMPLE, re.M)
    passed = re.findall(r"^    ((?:MODEL|EMBEDDING)_\w+): \$\{\1:?-", COMPOSE, re.M)
    assert len(named) == 21
    assert sorted(named) == sorted(passed)


def test_the_example_holds_no_real_address_or_key() -> None:
    assert set(re.findall(r"https?://([^/\s]+)", EXAMPLE)) == {"models.example.com"}
    assert re.findall(r"_KEY=(.*)", EXAMPLE) == ["'put-your-key-here'"] * 2
    assert re.findall(r"_PROVIDER=(.*)", EXAMPLE) == ["none", "none"]
