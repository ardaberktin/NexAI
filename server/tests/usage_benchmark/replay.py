"""Replay selected matrix conversations through Nex against a disposable llama-server socket."""

import argparse
import asyncio
import inspect
import json
import sys
from contextlib import contextmanager
from datetime import UTC, date, datetime
from itertools import groupby
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch
from uuid import uuid4

from conversation_fixtures import unlock
from nex.conversation.plan import choose
from nex.live.dialogue import Dialogue, Turn
from nex.live.session import Session
from nex.live_memory import LiveMemory
from nex.privacy import public
from nex.privacy.chat_history import ChatFollowups
from nex.privacy.requests import resolve
from nex.store import Store

from . import scorecard
from .checks import probes
from .fixtures import CHAT_CASES, VOICE_CASES, providers, receipt, restrict_io, snapshot


@contextmanager
def observe_plans(plans):
    async def observed(*args, **kwargs):
        plan = await choose(*args, **kwargs)
        plans.append(list(plan.tools))
        return plan
    with patch("nex.conversation.sync.choose", observed), patch("nex.live.public_reply.choose", observed):
        yield


class Conversation:
    def __init__(self, root, socket):
        self.store = Store(root, 0, 2**20)
        self.dialogue = Dialogue(LiveMemory(root), socket, None)
        self.loop = asyncio.get_running_loop()
        self.assistant = SimpleNamespace(store=self.store, settings=None, generate_conversation=self.generate)
        self.history = ChatFollowups()
        self.ws = AsyncMock()
        self.speech = Mock()
        self.speech.listen.return_value.vad.num_frames_required.return_value = 512
        self.speech.speak.side_effect = lambda _text, _language: iter(())
        self.session = Session(self.ws, "mac", "auto", "UTC", False, self.speech, self.dialogue, None)
        self.pending_id = None
        self.model_usage = []
        self.dialogue.local.event_hooks["response"].append(self.capture_usage)

    async def capture_usage(self, response):
        if response.url.path == "/v1/chat/completions":
            await response.aread()
            self.model_usage.append(response.json().get("usage", {}) if response.is_success
                                    else {"http_status": response.status_code})

    def generate(self, messages, config, language, limit, on_speech, **options):
        # The archive API runs in a request thread and shares the same inference client as voice.
        future = self.dialogue.complete(self.dialogue.local, messages, limit, temperature=0)
        return asyncio.run_coroutine_threadsafe(future, self.loop).result()

    def chat(self, identifier, prompt):
        options = {"agent_loop": True} if "agent_loop" in inspect.signature(public.chat).parameters else {}
        return public.chat(self.assistant, identifier, "mac", prompt, "auto", "UTC",
                           session=unlock(self.store), followups=self.history, **options)

    async def send(self, row, identifier):
        if row["case"] == "voice-private" and not row["prompt"]:
            if self.pending_id is None:
                raise ValueError("Preceding turn did not queue a private request")
            await asyncio.to_thread(resolve, self.store.privacy, "mac", unlock(self.store), self.pending_id,
                                    self.assistant, None)
            return self.pending_id, {}, []
        if row["surface"] == "chat":
            if row["case"] == "memory-roundtrip" and row["turn"] == "2":
                self.history.clear("mac")
            return identifier, await asyncio.to_thread(self.chat, identifier, row["prompt"]), []
        self.ws.reset_mock()
        self.speech.speak.reset_mock()
        turn = Turn(identifier, "mac", row["prompt"], "auto", "UTC", datetime.now(UTC))
        await self.session.respond(turn, b"")
        events = [call.args[0] for call in self.ws.send_json.await_args_list]
        result, = [event["reply"] for event in events if event["kind"] == "reply"]
        self.pending_id = identifier if result["engine"] == "private_request" else None
        return identifier, result, [call.args[0] for call in self.speech.speak.call_args_list]

    async def measure(self, row):
        reads, plans = [], []
        self.model_usage.clear()
        before = snapshot(self.store)
        local_day = datetime.now(UTC).date().isoformat()
        started = monotonic()
        with observe_plans(plans), providers(row["case"], reads):
            identifier, reply, speech = await self.send(row, str(uuid4()))
        latency = round((monotonic() - started) * 1000)
        after = snapshot(self.store)
        result = {"reply": reply, "speech_text": speech, "private": receipt(self.store, identifier),
                  "plans": plans, "reads": reads, "before": before, "after": after,
                  "usage": list(self.model_usage), "utc_date": local_day}
        result["checks"] = probes(row, result, before, after, local_day)
        return latency, result


def encode_observation(observation):
    def iso(value):
        if isinstance(value, date):
            return value.isoformat()
        raise TypeError(f"Unsupported trace value: {type(value).__name__}")
    return json.dumps(observation, ensure_ascii=False, default=iso)


async def run(args, rows):
    failures = 0
    meta = scorecard.metadata(args, "fixture")
    with args.output.open("x", encoding="utf-8", newline="") as file:
        output = scorecard.writer(file)
        for name, group in groupby(rows, key=lambda r: r["case"]):
            with TemporaryDirectory(prefix="nex-usage-") as root:
                convo = Conversation(root, args.socket)
                try:
                    for row in group:
                        try:
                            elapsed, observation = await convo.measure(row)
                            evidence = encode_observation(observation)
                            passed = all(observation["checks"].values())
                        except Exception as error:  # noqa: BLE001 - report a broken turn and finish independent cases
                            passed, elapsed = False, ""
                            evidence = encode_observation({"error": f"{type(error).__name__}: {error}"})
                        failures += not passed
                        row["surface"] = "voice-transcript" if row["surface"] == "live" else "chat"
                        output.writerow(meta | row | {"latency_ms": elapsed, "evidence": evidence})
                        file.flush()
                        print(f"{name} / {row['turn']}: {'pass' if passed else 'fail'} (probes)", flush=True)
                finally:
                    await convo.dialogue.close()
    return failures


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    scorecard.output_args(parser)
    parser.add_argument("--socket", type=Path, required=True)
    parser.add_argument("--surface", choices=("chat", "voice-transcript"), default="chat")
    args = parser.parse_args()
    args.socket = args.socket.resolve()
    allowed = CHAT_CASES if args.surface == "chat" else VOICE_CASES
    if not args.socket.is_socket() or set(args.case or ()) - set(allowed):
        parser.error(f"Supply a disposable model socket and cases supported on {args.surface}: {', '.join(allowed)}")
    rows = scorecard.select("core", "chat" if args.surface == "chat" else "live", args.case or allowed)
    restrict_io(args.socket)
    try:
        return int(bool(asyncio.run(run(args, rows))))
    except OSError as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    sys.exit(main())
