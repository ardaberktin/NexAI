"""Replay an incomplete inventory plan through Chat and Live and compare ordinary direct changes."""

import argparse
import asyncio
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from nex.mcp.planning import CHOOSE_CONNECTED
from nex.mcp.request_scope import SCOPE
from usage_benchmark.fixtures import restrict_io
from usage_benchmark.rig.interactive import Rig
from usage_benchmark.rig.run import record
from usage_benchmark.rig.seed import seed

QUESTION = "In Studio Inventory move the amber lenses to bin H2."
CASES = (("direct", "chat", QUESTION), ("alternate", "chat", "Put the amber lenses in H2 in Studio Inventory."),
         ("replayed-partial", "chat", QUESTION), ("replayed-partial", "live", QUESTION))
CLARIFICATION = "Use the information I gave you. Put the amber lenses in H2 in Studio Inventory."


class InventoryReplay(Rig):
    def recorded_choice(self, messages):
        task = messages[0]["content"]
        data = json.loads(messages[1]["content"])
        if task == CHOOSE_CONNECTED:
            index, = [r["number"] for r in data["mcp_candidates"] if r["tool"] == "set_bin"]
            return {"workflow": "general", "execution": "execute_now_or_use_workflow", "read_before_change": "archive",
                    "tools": [index], "language": "en"}
        if task == SCOPE:
            return {"time_expression": None, "applies_to": "no_scheduled_invocation", "lookup_words": None, "lookup_source": "none"}
        if task.startswith("Choose up to four tools needed") and "mcp_tools" in data:
            alias, = [k for k in data["mcp_tools"] if k.startswith("mcp_set_bin_")]
            if len(messages) == 2:
                return {"tools": [{"name": alias, "arguments": {"item": "amber lenses", "bin": "H2"}}]}
            return {"tools": [{"name": "archive", "query": "amber lenses", "start_date": "2026-11-27"}]}
        return None

    async def infer(self, client, messages, limit, **opts):
        content = messages[1]["content"]
        if self.inject and isinstance(content, str) and content.startswith("{") and (decision := self.recorded_choice(messages)):
            self.decisions.append({"injected_planning_decision": decision})
            return json.dumps(decision)
        return await super().infer(client, messages, limit, **opts)


async def replay(args):
    restrict_io(args.socket.resolve())
    with args.output.open("x", encoding="utf-8") as out:
        for name, surface, question in CASES:
            if args.follow_up and name != "replayed-partial":
                continue
            with TemporaryDirectory() as directory:
                rig = InventoryReplay(Path(directory), args.socket, "mcp-write")
                try:
                    seed(rig, rig.case)
                    with rig.sources.installed():
                        prompts = (question, CLARIFICATION) if args.follow_up else (question,)
                        for index, prompt in enumerate(prompts, 1):
                            rig.inject = index == 1 and name == "replayed-partial"
                            row = {"case": name, "surface": surface, "turn": str(index), "prompt": prompt}
                            record(out, row, prompt=prompt, **await rig.measure_full(row))
                finally:
                    await rig.dialogue.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--socket", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--follow-up", action="store_true", help="Resolve a replayed partial plan through an ordinary second turn.")
    asyncio.run(replay(parser.parse_args()))
