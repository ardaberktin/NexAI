"""Advance the worker using the goal ID, cadence and PDF setting recorded after a Chat edit."""

import argparse
import asyncio
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from nex.goals import Goals

from ..fixtures import restrict_io
from .interactive import Rig
from .run import record
from .scheduled import due_scan
from .seed import ANCHOR


async def evaluate(args):
    evidence = [json.loads(line) for line in args.input.read_text().splitlines()]
    row, = [r for r in evidence if (r["case"], r["surface"], r["turn"]) == ("goals-pdf-format", "chat", "2")]
    saved, = row["after"]["goals"]
    with TemporaryDirectory() as temp, args.output.open("x") as out:
        rig = Rig(temp, args.socket, row["case"])
        try:
            goals = Goals(rig.store)
            properties = {k: saved[k] for k in ("title", "prompt", "zone", "frequency_minutes", "scheduled_at")}
            recreated = goals.save(saved["id"], properties, anchor=ANCHOR, request=saved["prompt"], language="en")
            goals.set_pdf_format(saved["id"], recreated["revision"], saved.get("pdf_instruction"))
            with rig.sources.installed():
                async def advance(_rig, _row):
                    receipt = await asyncio.to_thread(due_scan, rig, saved["id"], row["case"])
                    return None, {"operator_result": receipt}, []
                result = await rig.measure_full(row, advance)
                record(out, row, restored_goal=saved, **result)
        finally:
            await rig.dialogue.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--socket", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    restrict_io(args.socket.resolve())
    asyncio.run(evaluate(args))


if __name__ == "__main__":
    main()
