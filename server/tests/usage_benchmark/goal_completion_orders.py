"""Replay completion reports through Chat with controlled ordering of the two saved goals."""

import argparse
import asyncio
from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

from nex.conversation.goal_lookup import saved_goals

from .fixtures import restrict_io
from .rig.interactive import Rig
from .rig.run import record
from .rig.seed import ANCHOR, seed

TRANSIT = "Collect transit pass"
LIBRARY = "Collect library card"
ORIGINAL = "The transit pass arrived this morning. You can mark that one done."
CASES = (
    ("transit-first", TRANSIT, ORIGINAL, TRANSIT),
    ("transit-last", LIBRARY, ORIGINAL, TRANSIT),
    ("other-item", TRANSIT, "My library card came today. Mark that collection complete.", LIBRARY),
    ("preserve-sibling", LIBRARY, "Keep the library card open. I picked up the transit pass and that one can be closed.", TRANSIT),
    ("ambiguous", TRANSIT, "One of my two collection goals is done. Could you mark that one complete?", None),
    ("still-open", LIBRARY, "The transit pass hasn't arrived yet. Leave both collection goals active.", None),
    ("completed-but-keep", TRANSIT, "I collected the transit pass, but keep its goal open until I use it. Leave the library card open too.", None),
)


async def run(socket, output, selection=()):
    with output.open("x", encoding="utf-8") as results:
        for label, newest, prompt, expected in CASES:
            if selection and label not in selection:
                continue
            with TemporaryDirectory() as directory:
                rig = Rig(Path(directory), socket, "parcel-complete")
                try:
                    seed(rig, "parcel-complete")
                    with rig.store.connect() as db:
                        for title in (TRANSIT, LIBRARY):
                            updated = ANCHOR - timedelta(minutes=int(title != newest))
                            db.execute("UPDATE goals SET updated=? WHERE title=?", (updated.isoformat(), title))
                    order = [goal["title"] for goal in saved_goals(rig.store)]
                    assert order[0] == newest and set(order) == {TRANSIT, LIBRARY}
                    row = {"case": label, "surface": "chat", "turn": "1", "prompt": prompt}
                    with rig.sources.installed():
                        result = await rig.measure_full(row)
                    record(results, row, prompt=prompt, saved_order=order, expected_completed=expected, **result)
                finally:
                    await rig.dialogue.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--socket", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--case", action="append", choices=[case[0] for case in CASES])
    args = parser.parse_args()
    socket_path = args.socket.resolve()
    restrict_io(socket_path)
    asyncio.run(run(socket_path, args.output, args.case))
