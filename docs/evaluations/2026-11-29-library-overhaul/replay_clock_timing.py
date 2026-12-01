"""Check timer evidence through local Chat and Live, including a previously observed invalid proposal."""

import argparse
import asyncio
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from nex.conversation.clock_evidence import CHECK_TIMING, CHOOSE_SOURCE, READ_TIMING
from nex.conversation.clock_planning import PLAN_CLOCK
from usage_benchmark.fixtures import restrict_io
from usage_benchmark.rig.interactive import Rig
from usage_benchmark.rig.run import record
from usage_benchmark.rig.seed import seed

CASES = (
    ("reference", "chat", ("Start a timer for 45 seconds.", "Set another timer for the same length.")),
    ("reference-tr", "chat", ("Çay için dört dakikalık zamanlayıcı başlat.", "Aynı süre için bir tane daha başlat.")),
    ("bare", "chat", ("Start a timer.",)),
    ("bare-live", "live", ("Start a timer.",)),
    ("replayed-default", "chat", ("Start a timer.",)),
    ("replayed-default-tr", "chat", ("Bir zamanlayıcı başlat.",)),
    ("replayed-duration", "chat", ("Start a timer for thirty seconds.",)),
    ("other-number", "chat", ("There are thirty tiles on my bench. Please start a timer.",)),
    ("other-interval", "chat", ("Yesterday I spent thirty minutes sorting my tiles.", "Start a new timer.")),
    ("fresh-timer", "chat", ("Start a timer for 45 seconds.", "Start a new timer.")),
    ("exposure", "chat", ("Start an exposure timer for thirty seconds.",)),
    ("tea-tr", "chat", ("Çay için dört dakikalık zamanlayıcı başlat.",)),
    ("deadline", "chat", ("Wake me tomorrow at seven in the morning.",)),
)


class ReplayedProposal(Rig):
    async def infer(self, client, messages, limit, **opts):
        if messages[0]["content"] in {CHOOSE_SOURCE, READ_TIMING, CHECK_TIMING}:
            self.decisions.append({"clock_evidence_input": json.loads(messages[1]["content"])})
        if (self.case.startswith("replayed-") and getattr(messages, "tools", None)
                and messages[0]["content"].startswith(PLAN_CLOCK) and not self.fault):
            self.fault = True
            fields = {"kind": "timer", "timing_words": self.latest, "duration_seconds": 1800}
            call = {"id": "recorded-default", "type": "function",
                    "function": {"name": "start_after_interval", "arguments": json.dumps(fields)}}
            self.decisions.append({"injected_clock_proposal": fields})
            return json.dumps({"content": "", "tool_calls": [call]})
        return await super().infer(client, messages, limit, **opts)


async def run(args):
    restrict_io(args.socket.resolve())
    with args.output.open("x", encoding="utf-8") as out:
        for name, surface, prompts in CASES:
            if args.case and name not in args.case:
                continue
            with TemporaryDirectory() as tmp:
                rig = ReplayedProposal(Path(tmp), args.socket, name)
                try:
                    seed(rig, "clock-missing")
                    with rig.sources.installed():
                        for index, prompt in enumerate(prompts, 1):
                            rig.latest = prompt
                            row = {"case": name, "surface": surface, "turn": str(index), "prompt": prompt}
                            record(out, row, prompt=prompt, **await rig.measure_full(row))
                finally:
                    await rig.dialogue.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--socket", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--case", action="append", choices=[case[0] for case in CASES])
    asyncio.run(run(parser.parse_args()))
