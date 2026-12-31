"""Downloads the local voices into speech-files/, checks them, and prepares the model. About 350 MB.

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
    print(f"The voices are ready in {folder}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
