"""Resume a held synthetic web-monitor occurrence from the goal and activity captured in the matrix."""

import argparse
import asyncio
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from nex.goals import Goals
from usage_benchmark.fixtures import restrict_io
from usage_benchmark.rig.interactive import Rig
from usage_benchmark.rig.scheduled import due_scan
from usage_benchmark.rig.seed import seed


def restore(rig, observation):
    goal = observation["reply"]["operator_result"]["after_retry"]
    assert goal["error"] and goal["next_run"] and goal["plan_state"]
    with rig.store.connect() as db:
        db.execute(
            """INSERT INTO goals (id,title,prompt,zone,interval_minutes,scheduled_at,status,created,updated,
               revision,next_run,last_checked,error,latest,original_request,reply_language,plan_state)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (goal["id"], goal["title"], goal["prompt"], goal["zone"], goal["frequency_minutes"],
             goal["scheduled_at"], goal["status"], goal["activity"][-1]["created"], goal["activity"][0]["created"],
             goal["revision"], goal["next_run"], goal["last_checked"], goal["error"], goal["latest"], goal["prompt"],
             "en", json.dumps(goal["plan_state"], ensure_ascii=False)),
        )
        db.executemany(
            "INSERT INTO goal_activity (goal_id,id,created,title,detail,artifact) VALUES (?,?,?,?,?,?)",
            [(goal["id"], a["id"], a["created"], a["title"], a["detail"], int(a["artifact"]))
             for a in reversed(goal["activity"])],
        )
    assert Goals(rig.store).detail(goal["id"]) == goal
    assert rig.state() == observation["after"]
    return goal["id"]


async def run(args):
    with args.worker.open(encoding="utf-8") as source:
        original, = (r for r in map(json.loads, source) if r["case"] == "agent-milestones" and int(r["turn"]) == 2)
    with TemporaryDirectory() as temporary:
        rig = Rig(Path(temporary), args.socket, original["case"])
        try:
            seed(rig, rig.case)
            with rig.sources.installed(), args.output.open("x", encoding="utf-8") as stream:
                identifier = restore(rig, original)
                rig.sources.room = "H8"

                async def retry(current_rig, _row):
                    result = await asyncio.to_thread(due_scan, current_rig, identifier, current_rig.case)
                    return None, {"operator_result": result}, []

                for attempt in range(1, 3):
                    identity = {"case": rig.case, "surface": "scheduled", "turn": attempt}
                    result = await rig.measure_full(identity, retry)
                    print(json.dumps(identity | result, ensure_ascii=False), file=stream, flush=True)
                    if not result["reply"]["operator_result"]["after_retry"]["error"]:
                        break
        finally:
            await rig.dialogue.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for option in ("socket", "worker", "output"):
        parser.add_argument(f"--{option}", type=Path, required=True)
    options = parser.parse_args()
    restrict_io(options.socket.resolve())
    asyncio.run(run(options))
