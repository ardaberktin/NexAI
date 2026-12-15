"""Drive the real live turn handler with an in-memory microphone and speaker."""

import asyncio
from contextlib import AsyncExitStack
from time import monotonic
from types import SimpleNamespace

import numpy as np

from nex.live import INPUT_RATE, OUTPUT_RATE
from nex.live.attention import Attention
from nex.live.dialogue import Dialogue
from nex.live.room_context import RoomContext
from nex.live.service import serve_live
from nex.live.speech import Speech
from nex.live.verify import Verifier
from nex.live_memory import LiveMemory
from nex.workspace_content import chat_history
from test_check_in_live import PRIVATE, LiveInvitationTests

FRAME = bytes(2048)
PERIOD = len(FRAME) / (2 * INPUT_RATE)


def microphone_input(voice, phrase):
    samples = np.asarray(np.clip(voice.generate(phrase), -1, 1) * 32767, dtype="<i2")
    positions = np.arange(0, len(samples), OUTPUT_RATE / INPUT_RATE)
    return bytes(10240) + np.interp(positions, np.arange(len(samples)), samples).astype("<i2").tobytes()


class Socket:
    def __init__(self, fixture, state, proactive):
        self.scope = fixture.ws.scope | {"nex.workspace": state}
        self.headers = fixture.ws.headers
        start = fixture.start(True) if proactive else {"wake": False}
        self.hello = start | {"language": "en", "thinking_mode": "off", "local_chime": True,
                              "archive_progress": True, "playback_pause": True}
        self.input = asyncio.Queue()
        self.invited = asyncio.Event()
        self.finished = asyncio.Event()
        self.opening_bytes = 0
        self.turns = 0
        self.turn_end = self.first_audio = self.reply = None
        self.due = self.gap = 0

    async def accept(self):
        pass

    async def close(self, **kwargs):
        self.finished.set()

    async def receive_json(self):
        return self.hello

    async def receive(self):
        return await self.input.get()

    async def send_json(self, event):
        if PRIVATE in str(event):
            raise AssertionError("Private activity detail in a public event")
        kind = event["kind"]
        if kind == "check_in_end":
            self.invited.set()
        elif kind == "turn":
            self.turns += 1
        elif kind == "turn_end":
            self.turn_end = monotonic()
        elif kind == "reply":
            self.reply = event["reply"]
            self.finished.set()

    async def send_bytes(self, data):
        if not data:
            return
        if self.turn_end is None:
            self.opening_bytes += len(data)
            return
        now = monotonic()
        if self.first_audio is None:
            self.first_audio = self.due = now
        self.gap = max(self.gap, now - self.due)
        self.due = max(now, self.due) + len(data) / (2 * OUTPUT_RATE)

    def feed(self, data):
        self.input.put_nowait({"type": "websocket.receive", "bytes": data})

    async def measure(self, voice, phrase):
        self.feed(FRAME)
        if "check_in" in self.hello:
            await asyncio.wait_for(self.invited.wait(), 15)
            if not self.opening_bytes:
                raise ValueError("Missing check-in invitation audio")
            await asyncio.sleep(self.opening_bytes / (2 * OUTPUT_RATE))
        else:
            await asyncio.sleep(0.4)

        audio = microphone_input(voice, phrase)
        for offset in range(0, len(audio), len(FRAME)):
            self.feed(audio[offset:offset + len(FRAME)])
            await asyncio.sleep(PERIOD)
        start = monotonic()
        for _ in range(32):
            self.feed(FRAME)
            if self.finished.is_set():
                break
            await asyncio.sleep(PERIOD)
        await asyncio.wait_for(self.finished.wait(), 25)
        if self.turns != 1 or not self.reply or not self.reply.get("text") or not self.first_audio:
            raise ValueError("Expected one completed turn with spoken audio")
        if self.first_audio < start:
            raise ValueError("Reply began before the end of input")
        return {"first_audio_s": round(self.first_audio - start, 4), "engine": self.reply["engine"],
                "turn_end_s": round(self.turn_end - start, 4), "max_gap_s": round(self.gap, 4)}


async def measure(args, speech, room, proactive, phrase):
    async with AsyncExitStack() as stack:
        fixture = LiveInvitationTests()
        stack.callback(fixture.doCleanups)
        fixture.setUp()
        dialogue = Dialogue(LiveMemory(fixture.store.root), args.runtime / "model.sock", None)
        stack.push_async_callback(dialogue.close)
        verifier = Verifier(args.assets, fixture.store.root)
        state = SimpleNamespace(active=asyncio.Lock(), dialogue=dialogue, speech=speech, verifier=verifier,
                                voices=None, attention=Attention(speech, dialogue, verifier, room=room))
        sock = Socket(fixture, state, proactive)
        task = asyncio.create_task(serve_live(sock, "mac"))
        try:
            result = await sock.measure(speech.english, phrase)
        finally:
            sock.input.put_nowait({"type": "websocket.disconnect"})
            await task
        if PRIVATE in str(chat_history(fixture.store)):
            raise AssertionError("Private activity detail in shared history")
        return result


async def run(args, question, report):
    speech = Speech(args.assets / "live")
    room = RoomContext.load(args.assets / "live")
    if room is None:
        raise ValueError("Install room-context assets before benchmarking")
    cases = [("live", False, question), ("proactive", True, question), ("accept", True, "Yes.")]
    for number in range(1, args.trials + 1):
        for mode, proactive, phrase in cases:
            with report.trial(mode, number) as result:
                result.update(await measure(args, speech, room, proactive, phrase))
