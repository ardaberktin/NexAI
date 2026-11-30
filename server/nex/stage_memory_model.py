"""Stage the pinned local memory encoder before starting Nex's services."""

import argparse
import os
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.request import urlopen

from .memory_encoder import ASSETS, MODEL_NAME, REPOSITORY, REVISION, verify_assets


def stage(assets, source=None):
    assets.mkdir(mode=0o700, parents=True, exist_ok=True)
    destination = assets / MODEL_NAME
    if destination.exists():
        verify_assets(destination)
        return destination
    with TemporaryDirectory(prefix=".stage-memory-", dir=assets) as staging:
        folder = Path(staging) / "model"
        folder.mkdir(mode=0o700)
        for name in ASSETS:
            remote = "onnx/model.onnx" if name == "model.onnx" else name
            url = f"https://huggingface.co/{REPOSITORY}/resolve/{REVISION}/{remote}"
            stream = (source / name).open("rb") if source else urlopen(url, timeout=120)
            with stream, (folder / name).open("xb") as target:
                shutil.copyfileobj(stream, target, length=1024 * 1024)
        verify_assets(folder)
        try:
            folder.rename(destination)
        except OSError:
            if not destination.is_dir():
                raise
            verify_assets(destination)
    return destination


if __name__ == "__main__":
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("assets", type=Path, help="host's shared assets directory")
    parser.add_argument("--source", type=Path, help="copy model.onnx and tokenizer.json from a local directory")
    options = parser.parse_args()
    print(stage(options.assets, options.source))
