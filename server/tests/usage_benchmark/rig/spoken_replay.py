"""Pass measured ASR output into complete live conversations for selected matrix cases."""

import argparse
import asyncio
import json
from itertools import groupby
from pathlib import Path
from tempfile import TemporaryDirectory

from ..fixtures import restrict_io
from ..scorecard import select
from .interactive import Rig
from .run import record
from .seed import seed


async def run(args):
    samples = {(r["case"], r["turn"]): r for line in args.recognition.read_text().splitlines()
               if (r := json.loads(line))}
    rows = select("develop", "live", args.case)
    with args.output.open("x") as out:
        for case, group in groupby(rows, lambda r: r["case"]):
            with TemporaryDirectory() as temp:
                rig = Rig(Path(temp), args.socket, case)
                try:
                    seed(rig, case)
                    with rig.sources.installed():
                        for row in group:
                            sample = samples[(case, row["turn"])]
                            data = await rig.measure_full(row | {"prompt": sample["transcript"]})
                            record(out, row, recognized=sample["transcript"], reference=sample["prompt"],
                                   audio_sha256=sample["sha256"], **data)
                finally:
                    await rig.dialogue.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", action="append", required=True)
    parser.add_argument("--recognition", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--socket", type=Path, required=True)
    args = parser.parse_args()
    restrict_io(args.socket.resolve())
    asyncio.run(run(args))


if __name__ == "__main__":
    main()
