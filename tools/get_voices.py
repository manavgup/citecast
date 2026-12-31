"""Downloads the local voices and the transcriber into speech-files/. About 500 MB.

    uv run --with onnx==1.24.0 python -m tools.get_voices

The model already works out a length for every sound. This adds that as an output, which gives the
time of each word (docs/proofs/2026-12-30-first-run.md).
"""

import hashlib
import os
import sys
import urllib.request
from pathlib import Path
from typing import Any

BASE = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0"
FILES = {
    "kokoro-v1.0.onnx": "7d5df8ecf7d4b1878015a32686053fd0eebe2bc377234608764cc0ef3636a6c5",
    "voices-v1.0.bin": "bca610b8308e8d99f32e6fe4197e7ec01679264efed0cac9140fe9c29f1fbf7d",
}
LENGTHS = "/encoder/Clip_output_0"
HEAR = "https://huggingface.co/Systran/faster-whisper-base.en/resolve/main"
HEAR_FILES = {
    "model.bin": "2a166925539a16005f14ff328359f9b9adb9dc4fb631bb3b227526862e93e2ef",
    "config.json": "f3bc3821e9fc76a27bae538e11ae5b677dcdd352b4600429ce7951d398569aeb",
    "tokenizer.json": "929c5252409436dce1b38a75d1abbcb5e132d170d8e324e4e04ed915fa2d22df",
    "vocabulary.txt": "ff77588746d3a2595d32ab5b69ffd7b95ce2441ac57533cb66fc3eb575a115cf",
}


def is_right(file: Path, wanted: str) -> bool:
    if not file.is_file():
        return False
    with file.open("rb") as data:
        return hashlib.file_digest(data, "sha256").hexdigest() == wanted


def main() -> int:
    folder = Path(os.environ.get("SPEECH_FILES", "speech-files"))
    folder.mkdir(parents=True, exist_ok=True)
    for name, wanted in FILES.items():
        if not is_right(folder / name, wanted):
            print(f"Downloading {name}", flush=True)
            urllib.request.urlretrieve(f"{BASE}/{name}", folder / name)  # noqa: S310
        if not is_right(folder / name, wanted):
            print(f"{name} is not the file we expected. It was not used.", file=sys.stderr)
            (folder / name).unlink()
            return 1
    target = folder / "kokoro-v1.0-lengths.onnx"
    if not target.is_file():
        import onnx  # pyright: ignore[reportMissingImports]

        tools: Any = onnx
        model = tools.load(folder / "kokoro-v1.0.onnx")
        kind = tools.TensorProto.FLOAT
        model.graph.output.append(tools.helper.make_tensor_value_info(LENGTHS, kind, None))
        # Renamed when it is whole, so stopping partway cannot leave half a model.
        partial = target.with_suffix(".partial")
        tools.save(model, partial)
        partial.replace(target)
    hear = folder / "whisper-base.en"
    hear.mkdir(parents=True, exist_ok=True)
    for name, wanted in HEAR_FILES.items():
        if not is_right(hear / name, wanted):
            print(f"Downloading {name}", flush=True)
            urllib.request.urlretrieve(f"{HEAR}/{name}", hear / name)  # noqa: S310
        if not is_right(hear / name, wanted):
            print(f"{name} is not the file we expected. It was not used.", file=sys.stderr)
            (hear / name).unlink()
            return 1
    print(f"The voices are ready in {folder}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
