"""Real voices, transcribed back. The fake tones cannot be heard as words."""

import pytest

from api.speech import audio
from api.speech.check import compare, inspect
from api.speech.contract import SpeechRequest
from api.speech.hear import Whisper
from api.speech.kokoro import KokoroProvider
from api.speech.say import say
from api.speech.settings import raw


def _speak(line: str) -> tuple[str, bytes]:
    spoken = say(tuple(line.split()), raw()["pronunciations"]).text
    made = KokoroProvider().synthesize(SpeechRequest(spoken, "af_heart"))
    done = audio.finish(made.samples, made.words)
    return spoken, done.samples


@pytest.mark.voices
@pytest.mark.proves("T-SPK-12", "M4.13")
def test_real_audio_is_heard_back_and_a_wrong_line_is_caught() -> None:
    hearer = Whisper()
    spoken, samples = _speak("The ratio did not change after the update.")
    report = inspect(samples, spoken, "The ratio did not change after the update.", hearer)
    assert not report.failed, report

    wanted, _ = _speak("Revenue rose by 8 percent.")
    _, wrong = _speak("Revenue rose by 9 percent.")
    caught = inspect(wrong, wanted, "Revenue rose by 8 percent.", hearer)
    assert caught.failed and "a number changed" in caught.reasons

    spoken_not, samples_not = _speak("Do not merge until the check passes.")
    heard_without = hearer.hear(_speak("Do merge until the check passes.")[1])
    dropped = compare(spoken_not, heard_without, "Do not merge until the check passes.")
    assert dropped.failed and "a negative changed" in dropped.reasons
    assert samples_not
