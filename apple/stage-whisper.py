"""Stage checksum-pinned, optional Whisper assets for recording transcription on a Mac or iPhone."""

import argparse
import hashlib
import os
import shutil
import tempfile
from pathlib import Path
from urllib.request import urlopen

REVISION = "bb53ee204431c90d314c1cc08d28d23e5b7927cc"
BASE = f"https://huggingface.co/csukuangfj/sherpa-onnx-whisper-base/resolve/{REVISION}"
FILES = {"base-encoder.int8.onnx": "0b8fb1304b6109976038efff5ace81720e00386f3ff6b54ee8c75291ca0a1e11",
         "base-decoder.int8.onnx": "9759d217388a01b3a4c7c15533201067b48ae819c4daafc8624e64b9409dc02d",
         "base-tokens.txt": "b34b360dbb493e781e479794586d661700670d65564001f23024971d1f2fa126"}


def verify(directory):
    for name, expected in FILES.items():
        digest = hashlib.sha256()
        with (directory / name).open("rb") as source:
            for block in iter(lambda: source.read(1024 * 1024), b""):
                digest.update(block)
        if digest.hexdigest() != expected:
            raise ValueError(f"Whisper checksum mismatch for {name}")


def stage(destination, source):
    if destination.exists():
        verify(destination)
        return
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=destination.parent) as temporary:
        bundle = Path(temporary) / "Whisper"
        bundle.mkdir()
        for name in FILES:
            stream = (source / name).open("rb") if source else urlopen(f"{BASE}/{name}", timeout=120)
            with stream, (bundle / name).open("wb") as out:
                shutil.copyfileobj(stream, out)
        verify(bundle)
        try:
            bundle.rename(destination)
        except OSError:
            if not destination.is_dir():
                raise
            verify(destination)


if __name__ == "__main__":
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    default = Path(__file__).resolve().parent / "NexVoiceCapture/Sources/NexVoiceCapture/Models/Whisper"
    parser.add_argument("--destination", type=Path, default=default)
    parser.add_argument("--source", type=Path, help="Copy already downloaded files without network access.")
    args = parser.parse_args()
    stage(args.destination, args.source)
