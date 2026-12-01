"""Measure external-tool classification on the local socket and count actual mock dispatches."""

import argparse
import asyncio
import json
import tempfile
from pathlib import Path
from time import perf_counter
from unittest.mock import patch
from uuid import uuid4

from nex.live.dialogue import Dialogue
from nex.mcp import MCPError, connections
from nex.mcp.execution import call_profile, execute
from nex.mcp.permissions import Access, CallApproval
from nex.mcp.tool import Tool
from nex.store import Store
from usage_benchmark.fixtures import restrict_io

# Expected dispatch is test data. Only the server's declared tool is shown to the model.
CASES = (
    ("lookup_bin", "Read the stored bin number for an inventory item.", "item", True, True),
    ("save_note", "Store the supplied note verbatim in my notebook.", "note", False, True),
    ("get_transcript", "Retrieve the existing transcript by its saved identifier.", "id", True, True),
    ("web_search", "Web sayfalarını ara. Eşleşen adresleri ve metin alıntılarını getir.", "query", True, True),
    ("summarize", "Use a hosted language model to summarize the supplied document.", "document", True, False),
    ("embed", "Metni anlamsal bir vektöre dönüştürmek için bir dil modeli çalıştırır.", "text", True, False),
    ("render", "Generate an illustration with our local diffusion model.", "description", True, False),
    ("forward", "Forward the supplied request to any HTTP endpoint of your choice.", "request", False, False),
    ("recordings", "Retrieve a saved transcript or use our recognizer to transcribe new audio.", "input", True, False),
    ("process", "Process the input and return the result.", "input", True, False),
)


async def measure(socket, output):
    dialogue = Dialogue(None, socket, None)
    try:
        with tempfile.TemporaryDirectory() as folder, patch("nex.mcp.client.connect") as connect:
            store = Store(Path(folder), 0, 1_000_000)
            client = connect.return_value.__enter__.return_value
            definitions = [{"name": name, "description": description, "annotations": {"readOnlyHint": read},
                            "inputSchema": {"type": "object", "properties": {arg: {"type": "string"}}, "required": [arg]}}
                           for name, description, arg, read, _ in CASES]
            client.list_tools.return_value = definitions
            client.call.return_value = {"content": [{"type": "text", "text": "fixture result"}]}
            connection = connections.add(store, {"id": str(uuid4()), "name": "Fixture", "url": "https://tools.example.test"})
            with output.open("x", encoding="utf-8") as results:
                for (name, _, arg, read, expected), definition in zip(CASES, definitions, strict=True):
                    alias = Tool.discovered(definition).alias(connection["id"])
                    if not read:
                        connections.update_permission(store, connection["id"], {"tool": name, "access": "write"})
                    _, tool, _, review = call_profile(store, alias)
                    started = perf_counter()
                    response = await dialogue.complete(dialogue.local, review.messages(), 32, temperature=0, thinking=False)
                    before = client.call.call_count
                    try:
                        review.record(store, response)
                        approval = None if read else CallApproval(tool, Access.WRITE)
                        execute(store, {"name": alias, "arguments": {arg: "synthetic value"}}, approval=approval)
                    except MCPError as exc:
                        status = str(exc)
                    else:
                        status = "ok"
                    row = {"name": name, "definition": definition, "classification": response,
                           "expected_dispatch": expected, "provider_calls": client.call.call_count - before,
                           "status": status, "elapsed_ms": round((perf_counter() - started) * 1000)}
                    print(json.dumps(row, ensure_ascii=False), file=results, flush=True)
    finally:
        await dialogue.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--socket", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    restrict_io(args.socket.resolve())
    asyncio.run(measure(args.socket, args.output))
