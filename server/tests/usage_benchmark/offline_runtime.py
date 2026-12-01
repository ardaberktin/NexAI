"""Exercise cold recall, missing assets and real socket failure in a disposable workspace."""

import argparse
import asyncio
import json
import os
import socket
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic
from unittest.mock import patch


async def sample(root, assets):
    model_socket = root / "absent-model.sock"
    external = []

    def observe(event, args):
        if event == "socket.getaddrinfo" or (event == "socket.connect" and args[0].family != socket.AF_UNIX):
            external.append(event)
            raise PermissionError("Offline evaluation denies public network access")

    sys.addaudithook(observe)
    from nex.active_memory import ActiveMemory

    from .fixtures import restrict_io
    from .rig.interactive import Rig
    from .rig.seed import goal

    restrict_io(model_socket)
    rig = Rig(root / "archive", model_socket, "offline-runtime")
    try:
        with patch.dict(os.environ, NEX_MEMORY_MODEL_DIR=str(root / "absent-weights")):
            memory = ActiveMemory(rig.store)
            memory.upsert("Sailing kit", "The brass compass is in my sailing kit.", sync_markdown=False)
            memory.upsert("Garden", "We planted tomatoes last spring.", sync_markdown=False)
            keys = [r["key"] for r in memory.recall("Sailing kit", limit=1)]
            missing = {"encoder_loaded": memory.encoder is not None, "returned": keys}
            assert missing == {"encoder_loaded": False, "returned": ["Sailing kit"]}
        with patch.dict(os.environ, NEX_MEMORY_MODEL_DIR=str(assets)):
            start = monotonic()
            memory = ActiveMemory(rig.store)
            assert memory.encoder is not None, "Supply the staged and verified multilingual memory model"
            keys = [r["key"] for r in memory.recall("Pusulam nerede?", limit=1)]
            cold = {"model": memory.encoder.model_id, "returned": keys, "elapsed_ms": round((monotonic() - start) * 1000)}
            assert keys == ["Sailing kit"]
            goal(rig.store, "Keep the original report")
            row = {"case": "offline-runtime", "surface": "chat", "turn": "1", "prompt": "Set a timer for eight minutes."}
            with rig.sources.installed():
                result = await rig.measure_full(row)
            assert result["reply"]["engine"] == "model_unavailable" and not result["reply"]["text"] and not result["speech"]
            for key in ("goals", "clocks", "sent", "pending"):
                assert result["after"][key] == result["before"][key], key
            assert not external, external
            return {"missing_assets": missing, "cold_assets": cold, "missing_socket": result,
                    "external_connection_attempts": external}
    finally:
        await rig.dialogue.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model-dir", type=Path, required=True)
    options = parser.parse_args()
    with TemporaryDirectory() as directory:
        print(json.dumps(asyncio.run(sample(Path(directory).resolve(), options.model_dir.resolve())), ensure_ascii=False))
