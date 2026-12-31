"""Downloads the transcriber that checks finished audio into speech-files/. About 640 MB, once.

    uv run python -m tools.get_listener

It is Whisper small.en (MIT licence), in the form that sherpa-onnx (Apache-2.0) reads.
"""

import os
import shutil
import sys
import tarfile
import tempfile
import urllib.request
from pathlib import Path

from tools.get_voices import is_right

NAME = "sherpa-onnx-whisper-small.en"
ADDRESS = f"https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/{NAME}.tar.bz2"
SHA256 = "0cdba2b8aaab69e04847f3427cc9709574112e67913a1a84b7fec3a8729faa9a"
FILES = ("small.en-encoder.int8.onnx", "small.en-decoder.int8.onnx", "small.en-tokens.txt")


def main() -> int:
    folder = Path(os.environ.get("SPEECH_FILES", "speech-files"))
    folder.mkdir(parents=True, exist_ok=True)
    if all((folder / name).is_file() for name in FILES):
        print(f"The transcriber is ready in {folder}")
        return 0
    with tempfile.TemporaryDirectory(dir=folder) as partial:
        archive = Path(partial) / "archive"
        print("Downloading the transcriber", flush=True)
        urllib.request.urlretrieve(ADDRESS, archive)
        if not is_right(archive, SHA256):
            print("The transcriber is not the file we expected. It was not used.", file=sys.stderr)
            return 1
        with tarfile.open(archive) as files:
            for name in FILES:
                source = files.extractfile(f"{NAME}/{name}")
                if source is None:
                    raise FileNotFoundError(name)
                # Renamed when it is whole, so stopping partway cannot leave half a file.
                with source, (Path(partial) / name).open("wb") as target:
                    shutil.copyfileobj(source, target)
                (Path(partial) / name).replace(folder / name)
    print(f"The transcriber is ready in {folder}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
