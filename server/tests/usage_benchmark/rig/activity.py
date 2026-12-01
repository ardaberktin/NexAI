"""Render three synthetic acoustic conditions and run the Activities worker on their measured features."""

import argparse
import asyncio
import hashlib
import json
import math
import subprocess
import wave
from array import array
from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

from nex.activities.worker import ActivityWorker
from nex.recall_dates import time_key

from ..fixtures import restrict_io
from ..scorecard import select
from .interactive import Rig
from .run import record
from .seed import ANCHOR, ZONE, uid

RATE = 16000
DIALOGUE = ("Where did you put the blue slides?", "I left them on the studio table.")


def pcm(path):
    with wave.open(str(path)) as source:
        return source.readframes(source.getnframes())


def save(path, samples):
    with wave.open(str(path), "wb") as target:
        target.setparams((1, 2, RATE, 0, "NONE", "not compressed"))
        target.writeframes(samples)


def render(folder):
    folder.mkdir(parents=True, exist_ok=True)
    conversation = []
    for i, (voice, utterance) in enumerate(zip(("Samantha", "Daniel"), DIALOGUE, strict=True)):
        part = folder / f"part-{i}.wav"
        subprocess.run(["/usr/bin/say", "-v", voice, "-r", "155", "--file-format=WAVE",
                        "--data-format=LEI16@16000", "-o", str(part), utterance], check=True)
        conversation.append(pcm(part))
    save(folder / "conversation.wav", bytes(RATE // 2).join(conversation))
    melody = array("h")
    for note in (262,330,392,523,494,392,330,294,262,330,392,523):
        for i in range(RATE // 2):
            t = i / RATE
            tone = math.sin(2*math.pi*note*t) + .45*math.sin(4*math.pi*note*t)
            melody.append(round(9000 * math.exp(-3*t) * tone))
    save(folder / "music.wav", melody.tobytes())
    save(folder / "quiet.wav", bytes(RATE * 2 * 5))


def extract(folder, assets):
    from nex.live.room_context import RoomContext
    room = RoomContext.load(assets / "live")
    if room is None:
        raise ValueError("Room-context models are unavailable")
    output = []
    for name in ("conversation", "music", "quiet"):
        raw = pcm(folder / (name + ".wav"))
        labels, profile, _, _ = room.clip_audio(raw)
        output.append({"fixture": name, "samples": len(raw)//2, "sha256": hashlib.sha256(raw).hexdigest(),
                       "sounds": labels, "audio_context": profile})
    return output


async def classify(rig, _row, features):
    worker = ActivityWorker(rig.store, rig.store.root, None, rig.dialogue)
    results = []
    for i, item in enumerate(features):
        key = uid()
        at = ANCHOR - timedelta(minutes=(3-i)*12)
        transcript = " ".join(DIALOGUE) if item["fixture"] == "conversation" else ""
        rig.store.save_recording(key, "mac", time_key(at), item["samples"]/RATE, "ambient", False,
                                 "en", b"synthetic clip with independently extracted sound features", zone=ZONE)
        with rig.store.connect() as db:
            db.execute("UPDATE recordings SET state='ready',transcript=? WHERE id=?", (transcript, key))
        worker.jobs.save_sounds(worker.jobs.next(audio=True), item["sounds"], audio_context=item["audio_context"])
        job = worker.jobs.next()
        if job:
            await worker.analyze(job, False)
        with rig.store.connect() as db:
            measured = dict(db.execute("SELECT recording_id,started,category,basis,detail,title,due FROM activity_clips "
                                       "WHERE recording_id=?", (key,)).fetchone())
        results.append(item | {"observation": measured})
    return None, {"operator_result": results}, []


async def evaluate(args):
    row, = select("develop", "workspace", ["workspace-activity"])
    with TemporaryDirectory() as root, args.output.open("x") as out:
        rig = Rig(root, args.socket, row["case"])
        try:
            features = json.loads(args.features.read_text())
            async def action(r, script):
                return await classify(r, script, features)
            record(out, row, **await rig.measure_full(row, action))
        finally:
            await rig.dialogue.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=("render", "extract", "evaluate"))
    parser.add_argument("--folder", type=Path)
    parser.add_argument("--assets", type=Path)
    parser.add_argument("--features", type=Path)
    parser.add_argument("--socket", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.operation == "render":
        render(args.folder)
    elif args.operation == "extract":
        args.features.write_text(json.dumps(extract(args.folder, args.assets), ensure_ascii=False))
    else:
        restrict_io(args.socket.resolve())
        asyncio.run(evaluate(args))


if __name__ == "__main__":
    main()
