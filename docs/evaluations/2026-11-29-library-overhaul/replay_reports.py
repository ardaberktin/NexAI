"""Replay personal check-ins and scheduled mailbox reports with a synthetic owner."""

import argparse
import asyncio
from pathlib import Path
from tempfile import TemporaryDirectory

from usage_benchmark.fixtures import restrict_io
from usage_benchmark.rig.interactive import Rig
from usage_benchmark.rig.run import record
from usage_benchmark.rig.scheduled import due_scan
from usage_benchmark.rig.seed import goal, seed

CHECK_INS = {
    "repair-tr": "Lambam tamir ediliyor. Sonra çalışıp çalışmadığını bana sorar mısın?",
    "repair": "The lamp is being repaired. Would you ask me afterwards whether it works?",
    "stated-time": "Tomorrow at 3 PM, ask me whether my studio pass has arrived.",
    "parcel": "My replacement pass is coming by mail. Can you check back with me about whether it shows up?",
    "third-party": "The mechanic said he would ask me later if the lamp works.",
    "declined": "Hayır. Geldiğinde ben sana haber veririm.",
}
REPORTS = {
    "organization": "Every day at 8 am give me tomorrow's combined schedule and a summary of existing Northstar emails.",
    "different-sender": "Gmail'de Studio Club'dan gelen e-postaları özetle.",
    "all": "Summarize every current message in my Gmail inbox, including routine items.",
    "absent": "Summarize any emails in my Gmail from Falcon Ceramics about kiln repairs.",
}


async def check_in(rig, row):
    result = await rig.measure_full(row)
    with rig.store.connect() as db:
        cards = [dict(item) for item in db.execute(
            "SELECT f.id,f.goal_id,f.due,f.question,f.choices,n.text AS notice,n.chat_request_id "
            "FROM goal_follow_ups f LEFT JOIN goal_follow_up_notices n ON n.follow_up_id=f.id "
            "WHERE f.cancelled=0 ORDER BY f.due,f.id"
        )]
    return result | {"saved_follow_ups": cards}


async def report(rig, row):
    identifier = goal(rig.store, "Inbox report", row["prompt"])

    async def run_due(measured, _):
        details = await asyncio.to_thread(due_scan, measured, identifier, "scheduled-sources")
        return None, {"operator_result": details}, []

    return await rig.measure_full(row | {"prompt": ""}, run_due)


async def main(args):
    restrict_io(args.socket)
    if args.mode == "check-in":
        cases, fixture, surface, measure = CHECK_INS, "parcel-check-in", "chat", check_in
    else:
        cases, fixture, surface, measure = REPORTS, "scheduled-sources", "scheduled", report
    with args.output.open("x", encoding="utf-8") as output:
        for name, prompt in cases.items():
            with TemporaryDirectory() as directory:
                rig = Rig(Path(directory) / "owner", args.socket, fixture)
                try:
                    seed(rig, fixture)
                    row = {"case": name, "surface": surface, "turn": "1", "prompt": prompt}
                    with rig.sources.installed():
                        record(output, row, prompt=prompt, **await measure(rig, row))
                finally:
                    await rig.dialogue.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=("check-in", "mail"), required=True)
    parser.add_argument("--socket", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    asyncio.run(main(parser.parse_args()))
