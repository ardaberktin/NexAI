"""Measure the backend portions of scenarios with unmeasured client hardware steps."""

import argparse
import asyncio
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

from conversation_fixtures import unlock
from nex.assistant import Assistant
from nex.live.attention import Attention
from nex.personal_files import PersonalFiles
from nex.privacy.requests import resolve
from nex.settings import Settings
from nex.worker import Worker

from ..fixtures import receipt, restrict_io
from .run import NATIVE, run
from .seed import ZONE, uid


def process_clip(rig, row):
    store = rig.store
    config = Settings(store.root)
    engines = SimpleNamespace(generate=lambda messages, tokens, _config, **_opts: rig.worker_text(messages, tokens))
    assistant = Assistant(store, engines, config)
    assistant.generate_conversation = rig.generate
    worker = Worker(store, engines, assistant, config)
    key = uid()
    device = "watch" if rig.case == "recorded-recovery" else "iphone"
    stamp = (datetime.now(UTC) - timedelta(seconds=5)).isoformat()
    args = (key, device, stamp, 4, "ambient", True, "en", b"synthetic post-transcription fixture")
    store.save_recording(*args, zone=ZONE)
    worker.local_transcript(key, device, row["prompt"])
    worker.process(worker.claim())
    if rig.case == "recorded-recovery":
        _, created = store.save_recording(*args, zone=ZONE)
        rig.sources.ledger.append({"duplicate_upload_created": created, "second_claim": bool(worker.claim())})
    recording = store.recording(key)
    reply = recording["reply"] or {}
    rig.sources.ledger.append({"clip_id": key, "transcript": recording["transcript"], "state": recording["state"],
                               "reply": reply})
    if rig.case == "recorded-private" and reply.get("engine") == "private_request":
        resolve(store.privacy, device, unlock(store, device), key, assistant, None)
    return key, reply, []


async def attend(rig, row):
    if not hasattr(rig, "attention"):
        rig.attention = Attention(Mock(), rig.dialogue, AsyncMock())
    message = row["prompt"]
    token = await rig.attention.check("mac", "en", b"", asyncio.Lock(), streaming_text=message)
    ticket = rig.attention.tickets.claim("mac", token) if token else None
    rig.sources.ledger.append({"standby_accepted": bool(ticket), "named": ticket.named if ticket else None})
    if not ticket:
        return None, {"engine": "no_reply"}, []
    return await rig.interact(row | {"prompt": ticket.text})


async def component(rig, row):
    if row["surface"] == "recorded":
        if row["turn"] == "2":
            return await rig.interact(row | {"surface": "chat"})
        return await asyncio.to_thread(process_clip, rig, row)
    if rig.case == "voice-attention" and row["turn"] != "3":
        return await attend(rig, row)
    if rig.case == "voice-speaker":
        PersonalFiles(rig.store.root).append("memory", "My tea preference is hojicha.", heading="## Preferences")
        for label in ("unverified", "recognized"):
            rig.speaker = label
            identifier, reply, speech = await rig.interact(row)
            item = receipt(rig.store, identifier) or {}
            rig.sources.ledger.append({"injected_speaker": label, "inbox_speaker": item.get("speaker"),
                                       "state": item.get("state"), "public_speech": speech})
        return identifier, reply, speech
    if rig.case == "voice-two-devices":
        manager = Attention(Mock(), rig.dialogue, AsyncMock())
        active = asyncio.Lock()
        async def offer(device):
            return await manager.check(device, "en", b"", active, streaming_text=row["prompt"])
        first = await offer("iphone")
        second = asyncio.create_task(offer("mac"))
        await asyncio.sleep(0)
        winner = manager.tickets.claim("iphone", first) if first else None
        other = await second
        rig.sources.ledger.append({"first_claimed": bool(winner), "second_offered": bool(other)})
        if not winner:
            return None, {"engine": "no_reply"}, []
        return await rig.interact(row | {"prompt": winner.text})
    if rig.case == "workspace-activity" or rig.case == "voice-offline" and row["turn"] == "1":
        return None, {"needs_device": NATIVE[rig.case]}, []
    return await rig.interact(row)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--socket", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--case", action="append")
    args = parser.parse_args()
    args.phase = "device"
    restrict_io(args.socket.resolve())
    asyncio.run(run(args, action_override=component))


if __name__ == "__main__":
    main()
