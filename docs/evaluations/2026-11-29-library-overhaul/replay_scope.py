"""Replay the published scope prompts with a local model and fresh synthetic accounts."""

import argparse
import asyncio
import gzip
import json
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory

from nex.accounts.write_tools import ACTIONS
from nex.conversation.agenda_planning import confirm_account_read
from nex.conversation.check_in_request import requested_check_in
from nex.conversation.plan import Turn
from nex.live.dialogue import Dialogue
from usage_benchmark.fixtures import restrict_io
from usage_benchmark.rig.interactive import Rig
from usage_benchmark.rig.run import record
from usage_benchmark.rig.seed import seed

EVIDENCE = Path(__file__).with_name("evidence.jsonl.gz")
CHAT_FIXTURES = {
    "lamp-check-in": "parcel-check-in", "quoted-check-in": "parcel-check-in", "declined-check-in": "parcel-check-in",
    "third-party-check-in": "parcel-check-in",
    "calendar-lookup-and-change": "agenda-event", "calendar-complete-details": "agenda-event",
}


def inputs(mode, path):
    series = "typed request scope" if mode == "choice" else "signed-in request scope"
    with gzip.open(path, "rt", encoding="utf-8") as stream:
        for line in stream:
            row = json.loads(line)
            if row["series"] != series or row.get("model") != "qwen":
                continue
            if mode == "choice":
                yield {key: row[key] for key in ("case", "service", "question", "expected")}
            else:
                yield {key: row["observation"][key] for key in ("case", "surface", "turn", "prompt")}


async def choice(dialogue, item):
    calls = []

    async def generate(messages, limit):
        result = await dialogue.complete(dialogue.local, messages, limit, temperature=0, thinking=False)
        calls.append(result)
        return result

    question, service = item["question"], item["service"]
    if service == "contact":
        selected = await requested_check_in({"question": question, "history": []}, generate)
        decision = selected
    else:
        menu = {alias: (entry.server, entry.tool) for alias, entry in ACTIONS.items() if entry.account == service}
        history = ({"kind": "question", "text": "Add a task to file the proof."},
                   {"kind": "answer", "text": "I added the task."})
        turn = Turn("test", "mac", question, "auto", "America/Vancouver", history=history, mcp_tools=menu,
                    started=datetime.fromisoformat("2026-11-27T20:00:00+00:00"))
        plan = await confirm_account_read(turn, {"name": service, "start_date": "2026-11-28"}, generate)
        selected = list(plan.tools) if plan else []
        decision = bool(selected)
    return item | {"selection": selected, "decision": decision, "calls": calls}


async def replay(args):
    restrict_io(args.socket)
    items = list(inputs(args.mode, args.evidence))
    if len(items) != (22 if args.mode == "choice" else len(CHAT_FIXTURES)):
        raise ValueError("The evidence is missing scope prompts for this evaluation.")
    with args.output.open("x", encoding="utf-8") as out:
        if args.mode == "choice":
            dialogue = Dialogue(None, args.socket, None)
            try:
                for item in items:
                    print(json.dumps(await choice(dialogue, item), ensure_ascii=False), file=out, flush=True)
            finally:
                await dialogue.close()
        else:
            for row in items:
                fixture = CHAT_FIXTURES[row["case"]]
                with TemporaryDirectory() as folder:
                    rig = Rig(Path(folder) / "owner", args.socket, fixture)
                    try:
                        seed(rig, fixture)
                        with rig.sources.installed():
                            record(out, row, prompt=row["prompt"], **await rig.measure_full(row))
                    finally:
                        await rig.dialogue.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=("choice", "chat"), required=True)
    parser.add_argument("--socket", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--evidence", type=Path, default=EVIDENCE)
    asyncio.run(replay(parser.parse_args()))
