"""Verify the Turkish voice files and make them available to EMA's offline Hub loader."""

import hashlib
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

from huggingface_hub import hf_hub_download

REPO = "canberkkkkkk/ema-lightning"
REVISION = "e7c96f2fc0ba843cd0f86e02786655bb56f50df8"
ASSETS = {
    "config.json": "27546c470dd4e86d9ab8172fd1c85c45a4bffdf52d9ccb3f511c4b0c3ae38241",
    "ema.pt": "95aec03dafbe0e1d69bca774ab597c779464729a14bc99bfcb52480090c7dfe6",
    "decoder.pt": "9595819b173f411340f63d11332695121a97f8bf1f6d8b6fef0b21cf99c7ad67",
}


def stage():
    for name, digest in ASSETS.items():
        path = Path(hf_hub_download(REPO, name, revision=REVISION))
        with path.open("rb") as source:
            if hashlib.file_digest(source, "sha256").hexdigest() != digest:
                raise ValueError(f"Checksum mismatch for {name}")
    # EMA 1.1.2 requests refs/main. Advance this dedicated cache reference only after every file verifies.
    refs = path.parent.parent.parent / "refs"
    refs.mkdir(exist_ok=True)
    with NamedTemporaryFile("w", dir=refs, delete=False) as ref:
        ref.write(REVISION)
    Path(ref.name).replace(refs / "main")


if __name__ == "__main__":
    os.umask(0o077)
    stage()
