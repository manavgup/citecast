"""Makes the sound of a whole episode. test_speech.py runs this with every network taken away."""

import socket
import sys

from api.episodes import sample
from api.speech import audio, settings
from api.speech.contract import SpeechRequest, check
from api.speech.say import say

VOICES = {"host_a": "warm", "host_b": "bright"}


def main() -> None:
    try:
        socket.create_connection(("1.1.1.1", 443), timeout=3)
    except OSError:
        pass
    else:
        sys.exit("There is a network, so this proves nothing.")
    known = settings.read(settings.raw(), "kokoro")
    engine = settings.ADAPTERS[known.provider]()
    seconds = 0
    for chapter in sample.read(sample.FILE.with_name("rbc-q4-2026.json")).chapters:
        sound = b""
        for line in chapter.segments:
            words = tuple(word for sentence in line.sentences for word in sentence[0].split())
            text = say(words, known.pronunciations).text
            request = SpeechRequest(text, known.voices[VOICES[line.speaker]])
            made = engine.synthesize(request)
            check(request, made)
            sound += audio.finish(made.samples, made.words).samples
        audio.for_player(sound)
        seconds += len(sound) // 2 // audio.SAMPLE_RATE
    print(seconds)


if __name__ == "__main__":
    main()
