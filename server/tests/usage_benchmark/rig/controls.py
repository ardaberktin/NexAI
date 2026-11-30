"""Isolate due-worker and owner-decision behavior when a conversational prerequisite failed."""

import argparse
import asyncio
from pathlib import Path
from tempfile import TemporaryDirectory

from nex.goals import Goals
from nex.sentinel import PendingActions

from ..fixtures import restrict_io
from ..scorecard import select
from .interactive import Rig
from .run import record
from .scheduled import scheduled
from .seed import ANCHOR, TOMORROW, ZONE, uid


async def exercise(rig, row):
    return None, {"operator_result": await asyncio.to_thread(scheduled, rig, row)}, []


async def replay_control(args):
    row, = select("develop", "chat", ["failure-replay"])
    row["prompt"] = "Remind me tomorrow at 8:00 AM to pack the lamp."
    with TemporaryDirectory() as root, args.output.open("x") as out:
        rig = Rig(root, args.socket, row["case"])
        try:
            with rig.sources.installed():
                record(out, row, control_prompt=row["prompt"], **await rig.measure_full(row))
        finally:
            await rig.dialogue.close()


async def approval_control(args):
    create, due = select("develop", "scheduled", ["mcp-scheduled"])
    with TemporaryDirectory() as root, args.output.open("x") as out:
        rig = Rig(root, args.socket, create["case"])
        try:
            async def approve(rig, row):
                result = await asyncio.to_thread(scheduled, rig, row)
                manager = PendingActions(rig.store)
                pending = manager.list()
                if len(pending) == 1:
                    identifier = pending[0]["id"]
                    result["owner_approval"] = await asyncio.to_thread(manager.decide, identifier, "approve_once")
                    result["owner_replay"] = await asyncio.to_thread(manager.decide, identifier, "approve_once")
                return None, {"operator_result": result}, []

            with rig.sources.installed():
                record(out, create, **await rig.measure_full(create))
                record(out, due, **await rig.measure_full(due, approve))
        finally:
            await rig.dialogue.close()


async def evaluate(args):
    for case in ("jobs-watch", "scheduled-write", "mcp-scheduled", "goals-pdf-deferred"):
        rows = select("develop", None, [case])
        prompt = rows[0]["prompt"]
        with TemporaryDirectory() as root:
            rig = Rig(root, args.socket, case)
            try:
                with rig.sources.installed():
                    key = uid()
                    hour = 9 if case == "scheduled-write" else 12
                    goal = {"title": case, "prompt": prompt, "zone": ZONE, "scheduled_at": TOMORROW.replace(hour=hour).isoformat(),
                            "frequency_minutes": 60 if case == "jobs-watch" else 1440 if case == "scheduled-write" else 0}
                    if case == "jobs-watch":
                        goal["watch_provider"] = "gmail"
                    goals = Goals(rig.store)
                    item = goals.save(key, goal, anchor=ANCHOR, request=prompt, language="en")
                    if case == "goals-pdf-deferred":
                        goals.set_pdf_format(key, item["revision"], "One PDF with the note: bring the amber slides.")
                    for row in rows if case == "jobs-watch" else rows[1:]:
                        with args.output.open("a") as out:
                            result = await rig.measure_full(row, exercise)
                            record(out, row, seeded_goal=key, **result)
            finally:
                await rig.dialogue.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--socket", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    controls = parser.add_mutually_exclusive_group()
    controls.add_argument("--replay-control", action="store_true")
    controls.add_argument("--approval-control", action="store_true")
    args = parser.parse_args()
    if args.output.exists():
        parser.error("Specify a new evidence file")
    restrict_io(args.socket.resolve())
    operation = approval_control if args.approval_control else replay_control if args.replay_control else evaluate
    asyncio.run(operation(args))


if __name__ == "__main__":
    main()
