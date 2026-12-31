"""Chapter files join without a gap, click or loudness change a listener would notice (PLY-007)."""

import array
import subprocess
import tempfile
from pathlib import Path

import pytest

from api.speech.audio import LOUDNESS, measure_file
from api.speech.audio_jobs import BREATH_MS
from api.speech.contract import SAMPLE_RATE
from api.tests.listening import Player

# Proof B measured about 10 ms of silence at a join in Chromium, and 16 ms at most.
JOIN_SLACK_MS = 40
# A click is a jump of more than this between neighbouring samples, as a share of full scale.
CLICK = 0.25
# Segment files and the chapter file should sit at the same loudness, within the format's 1 LUFS.
LOUDNESS_SLACK = 1.0


def pcm(data: bytes) -> array.array[int]:
    """The samples a listener hears, from the file the player is given."""
    with tempfile.TemporaryDirectory() as folder:
        source = Path(folder) / "in.m4a"
        source.write_bytes(data)
        command = [
            "ffmpeg",
            "-hide_banner",
            "-nostats",
            "-i",
            str(source),
            "-f",
            "s16le",
            "-ac",
            "1",
            "-ar",
            str(SAMPLE_RATE),
            "pipe:1",
        ]
        done = subprocess.run(command, capture_output=True, timeout=60, check=True)
    return array.array("h", done.stdout)


def fetch(player: Player, url: str) -> bytes:
    answer = player.http.get(url)
    assert answer.status_code == 200, answer.text
    return answer.content


def loudness(data: bytes) -> float:
    with tempfile.TemporaryDirectory() as folder:
        file = Path(folder) / "clip.m4a"
        file.write_bytes(data)
        return measure_file(file)[0]


def silence_ms(samples: array.array[int], at_ms: int, window_ms: int = 220) -> int:
    """How long the sound stays quiet around a join, in milliseconds."""
    start = max(0, (at_ms - window_ms) * SAMPLE_RATE // 1000)
    end = min(len(samples), (at_ms + 60) * SAMPLE_RATE // 1000)
    quiet = 0
    longest = 0
    for sample in samples[start:end]:
        if abs(sample) < 0.01 * 32767:
            quiet += 1
            longest = max(longest, quiet)
        else:
            quiet = 0
    return longest * 1000 // SAMPLE_RATE


def click_at(samples: array.array[int], at_ms: int) -> float:
    place = min(max(1, at_ms * SAMPLE_RATE // 1000), len(samples) - 1)
    return abs(samples[place] - samples[place - 1]) / 32767


@pytest.mark.proves("T-PLY-07", "M5.5")
def test_a_chapter_file_joins_like_one_recording(player: Player) -> None:
    chapters = player.playlist["chapters"]
    assert chapters and all(chapter["audio"] for chapter in chapters)
    for chapter in chapters:
        audio = chapter["audio"]
        joined = fetch(player, audio["url"])
        samples = pcm(joined)
        chapter_loudness = loudness(joined)
        assert abs(chapter_loudness - LOUDNESS) <= LOUDNESS_SLACK
        items = [
            item
            for item in player.items
            if item["chapter"] == chapter["number"] and item["origin"] == "script"
        ]
        starts = audio["starts"]
        previous = None
        for item in items:
            render = item["render"]
            part = fetch(player, render["url"])
            assert abs(loudness(part) - chapter_loudness) <= LOUDNESS_SLACK
            begin = starts[item["segment_version_id"]]
            if previous is not None:
                # Join silence is the line's own end, plus a breath when the speaker changes.
                quiet = silence_ms(samples, begin)
                breath = BREATH_MS if previous["speaker_id"] != item["speaker_id"] else 0
                expected = 150 + breath
                assert quiet <= expected + JOIN_SLACK_MS
                assert click_at(samples, begin) < CLICK
            previous = item
        # One file is no louder at the joins than a listener would hear from the parts themselves.
        for item in items[1:]:
            assert click_at(samples, starts[item["segment_version_id"]]) < CLICK


@pytest.mark.proves("M5.5")
def test_playlist_items_still_point_to_segments_inside_the_chapter_file(player: Player) -> None:
    for chapter in player.playlist["chapters"]:
        starts = chapter["audio"]["starts"]
        for item in player.items:
            if item["chapter"] != chapter["number"] or item["origin"] != "script":
                continue
            assert item["segment_version_id"] in starts
            assert starts[item["segment_version_id"]] >= 0
            # The chapter file is what the player should use; the segment file is still there.
            assert player.http.get(chapter["audio"]["url"]).status_code == 200
            assert player.http.get(item["render"]["url"]).status_code == 200
