"""Exercise all eligible surface rows and write resumable, case-isolated JSONL evidence."""

import argparse
import asyncio
import json
from itertools import groupby
from pathlib import Path
from tempfile import NamedTemporaryFile, TemporaryDirectory

from .. import scorecard
from ..fixtures import restrict_io
from .interactive import Rig
from .seed import seed

NATIVE = {
    "screen-share": "macOS screen-sharing consent and live pixels",
    "voice-attention": "address detection and addressed follow-up audio",
    "voice-barge": "simultaneous live playback and speech interruption",
    "voice-pause": "microphone capture and utterance endpointing",
    "voice-speaker": "enrolled and second speaker with device identity",
    "voice-two-devices": "two paired live microphones and device arbitration",
    "voice-watch": "Apple Watch and iPhone relay",
    "voice-offline": "offline and reconnected phone transport",
    "workspace-activity": "three timestamped acoustic samples and the sound worker",
    "recorded-question": "recorded wake, transcription and queued audio",
    "recorded-incidental": "recorded incidental speech and address detection",
    "recorded-recovery": "offline Watch transfer, reconnect and archived recording",
    "recorded-private": "recorded private handoff and iPhone approval",
}


def choose_phase(row):
    if row["case"] in NATIVE:
        return "device"
    if row["surface"] in {"scheduled", "workspace"} or row["case"] in {
        "goals-pdf-deferred", "sentinel-approve", "sentinel-deny", "archive-activities",
    }:
        return "workers"
    return "interactive"


def record(output, row, **data):
    evidence = {k: row[k] for k in ("case", "surface", "turn")}
    print(json.dumps(evidence | data, ensure_ascii=False, default=str), file=output, flush=True)
    print(row["case"], row["surface"], row["turn"], data.get("blocked") or data.get("error") or "observed", flush=True)


def completed_groups(path, rows):
    if not path.exists():
        return set()
    contents = path.read_bytes()
    lines = contents.splitlines(keepends=True)
    truncated = bool(lines and not lines[-1].endswith(b"\n"))
    # Each record is flushed with its newline. Discard an unfinished final record and replay that conversation.
    entries = [json.loads(line) for line in (lines[:-1] if truncated else lines)]
    observed = {scorecard.key(row) for row in entries}
    if len(observed) != len(entries):
        raise ValueError("Duplicate evidence keys in resume file")
    groups = groupby(rows, key=lambda row: (row["case"], row["surface"]))
    partial = {k for _, group in groups if (keys := {scorecard.key(r) for r in group}) - observed for k in keys}
    if truncated or partial & observed:
        # Recreate the entire conversation so references and receipts share the same store after a restart.
        with NamedTemporaryFile("w", dir=path.parent, delete=False) as replacement:
            for entry in entries:
                if scorecard.key(entry) not in partial:
                    print(json.dumps(entry, ensure_ascii=False), file=replacement)
        Path(replacement.name).replace(path)
    return observed - partial


async def run(args, *, action_override=None):
    rows = [r for r in scorecard.select("develop", None, args.case) if choose_phase(r) == args.phase
            and r["case"] not in getattr(args, "skip", ())]
    if not rows:
        raise ValueError("No rows match this phase")
    done = completed_groups(args.output, rows)
    with args.output.open("a") as out:
        for (case, surface), grouped in groupby(rows, lambda r: (r["case"], r["surface"])):
            turns = list(grouped)
            if all(scorecard.key(r) in done for r in turns):
                continue
            if args.phase == "device" and action_override is None:
                for r in turns:
                    if scorecard.key(r) not in done:
                        record(out, r, blocked=NATIVE[case])
                continue
            from . import workers
            with TemporaryDirectory() as tmp:
                root = Path(tmp)
                rig = Rig(root / "first", args.socket, case)
                try:
                    seed(rig, case)
                    with rig.sources.installed():
                        for row in turns:
                            if case == "privacy-isolation" and row["turn"] == "2":
                                await rig.dialogue.close()
                                rig = Rig(root / "second", args.socket, case)
                            if case == "model-thinking":
                                rig.thinking = False
                            action = action_override or (workers.perform if args.phase == "workers" else None)
                            data = await rig.measure_full(row, action)
                            if case == "model-thinking":
                                other = Rig(root / "thinking-on", args.socket, case)
                                other.thinking = True
                                props = await other.dialogue.local.get("/props")
                                props.raise_for_status()
                                if "qwen3.5-4b" in props.json().get("model_path", "").lower():
                                    other.dialogue.local_model_id = lambda: "qwen-3.5-4b"
                                try:
                                    data["thinking_on"] = await other.measure_full(row)
                                finally:
                                    await other.dialogue.close()
                            if scorecard.key(row) not in done:
                                record(out, row, **data)
                                done.add(scorecard.key(row))
                except Exception as exc:  # noqa: BLE001 - retain fixture errors and continue independent conversations
                    for row in turns:
                        if scorecard.key(row) not in done:
                            record(out, row, error=f"fixture: {type(exc).__name__}: {exc}")
                finally:
                    await rig.dialogue.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--phase", choices=("interactive", "workers", "device"), required=True)
    parser.add_argument("--case", action="append")
    parser.add_argument("--skip", action="append", default=[])
    parser.add_argument("--socket", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    restrict_io(args.socket.resolve())
    asyncio.run(run(args))


if __name__ == "__main__":
    main()
