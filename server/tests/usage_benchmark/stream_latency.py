"""Time the first user-visible text delta on a local model socket using Nex's normal streaming client."""

import argparse
import asyncio
import json
from pathlib import Path
from time import perf_counter

from nex.live.dialogue import Dialogue
from usage_benchmark.fixtures import restrict_io

PROMPTS = (
    "Explain how a sundial works in one sentence.",
    "Bir pusulanın nasıl çalıştığını bir cümlede anlat.",
    "Give one advantage of using a notebook.",
    "Bir serada nemi nasıl ölçeriz?",
    "What is the difference between a prism and a lens?",
    "Mavi ile sarı boyayı karıştırırsam hangi renk olur?",
    "Suggest a short title for a journal about pottery.",
    "Mercimeklerin ıslatılması neden gerekebilir?",
    "Why is the sky darker at night?",
    "Bir orkestra şefinin görevini bir cümleyle anlat.",
)


async def sample(client, index, question):
    first = None
    start = perf_counter()

    async def delta(value):
        nonlocal first
        if first is None and value.strip():
            first = perf_counter() - start

    answer = await client.stream_complete(
        client.local, [{"role": "user", "content": question}], 80, delta, temperature=0, thinking=False)
    if first is None or not answer:
        raise RuntimeError(f"No visible model output for prompt {index}")
    return {"index": index, "prompt": question, "first_text_ms": round(first * 1000),
            "elapsed_ms": round((perf_counter() - start) * 1000)}


async def measure(options):
    client = Dialogue(None, options.socket, None)
    try:
        with options.output.open("a", encoding="utf-8") as output:
            for index in range(options.parity, len(PROMPTS), 2):
                row = await sample(client, index, PROMPTS[index])
                print(json.dumps(row, ensure_ascii=False), file=output, flush=True)
    finally:
        await client.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--socket", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--parity", type=int, required=True, choices=[0, 1])
    options = parser.parse_args()
    restrict_io(options.socket.resolve())
    asyncio.run(measure(options))
